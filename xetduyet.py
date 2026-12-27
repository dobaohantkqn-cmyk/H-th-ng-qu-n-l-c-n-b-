import hashlib
import json
from contextlib import closing

from flask import (
    Blueprint, g, request, render_template,
    redirect, url_for, abort
)

from database import ket_noi
from cancu import lay_ho_so
from baocao import lay_cancu_bao_cao, ngay_hop_le


xetduyet_bp = Blueprint("xetduyet", __name__)

NHAP = "Chưa trình"
CHO = "Chờ xét duyệt"
TRA = "Trả lại bổ sung"
DUYET = "Đã duyệt hồ sơ"

TRANG_THAI = (NHAP, CHO, TRA, DUYET)


# ==========================================
# 1. TẠO BẢNG VÀ KHÓA CHỈNH SỬA
# ==========================================

def khoi_tao_xetduyet():

    with closing(ket_noi()) as conn:

        conn.executescript("""
            CREATE TABLE IF NOT EXISTS XETDUYET (
                MaViPham INTEGER NOT NULL,
                MaDonVi INTEGER NOT NULL,

                TrangThai TEXT NOT NULL CHECK (
                    TrangThai IN (
                        'Chờ xét duyệt',
                        'Trả lại bổ sung',
                        'Đã duyệt hồ sơ'
                    )
                ),

                LanTrinh INTEGER NOT NULL,
                PhienBan TEXT NOT NULL,
                MaNguoiTrinh INTEGER NOT NULL,

                PRIMARY KEY (MaViPham, MaDonVi),

                FOREIGN KEY (MaViPham, MaDonVi)
                    REFERENCES VIPHAM(MaViPham, MaDonVi),

                FOREIGN KEY (MaNguoiTrinh)
                    REFERENCES TAIKHOAN(MaTaiKhoan)
            );

            CREATE TABLE IF NOT EXISTS LICHSU_XETDUYET (
                ID INTEGER PRIMARY KEY AUTOINCREMENT,

                MaViPham INTEGER NOT NULL,
                MaDonVi INTEGER NOT NULL,

                LanTrinh INTEGER NOT NULL,
                HanhDong TEXT NOT NULL,

                MaTaiKhoan INTEGER NOT NULL,
                HoTenNguoiThucHien TEXT NOT NULL,

                YKien TEXT NOT NULL,
                PhienBan TEXT NOT NULL,

                ThoiGian TEXT NOT NULL
                    DEFAULT CURRENT_TIMESTAMP,

                FOREIGN KEY (MaViPham, MaDonVi)
                    REFERENCES VIPHAM(MaViPham, MaDonVi),

                FOREIGN KEY (MaTaiKhoan)
                    REFERENCES TAIKHOAN(MaTaiKhoan)
            );

            CREATE INDEX IF NOT EXISTS idx_ls_xetduyet
                ON LICHSU_XETDUYET(
                    MaDonVi, MaViPham, ID
                );
        """)

        # Khóa hồ sơ và căn cứ khi đang chờ duyệt
        # hoặc đã duyệt.

        for bang, thao_tac, dong in (
            ("VIPHAM", "UPDATE", "OLD"),
            ("VIPHAM", "DELETE", "OLD"),
            ("CANCU_VIPHAM", "INSERT", "NEW"),
            ("CANCU_VIPHAM", "UPDATE", "OLD"),
            ("CANCU_VIPHAM", "UPDATE", "NEW"),
            ("CANCU_VIPHAM", "DELETE", "OLD")
        ):

            conn.execute(f"""
                CREATE TRIGGER IF NOT EXISTS
                    xd_{bang}_{thao_tac}_{dong}

                BEFORE {thao_tac} ON {bang}

                WHEN EXISTS (
                    SELECT 1 FROM XETDUYET X

                    WHERE X.MaViPham = {dong}.MaViPham
                    AND X.MaDonVi = {dong}.MaDonVi

                    AND X.TrangThai IN (
                        'Chờ xét duyệt',
                        'Đã duyệt hồ sơ'
                    )
                )

                BEGIN
                    SELECT RAISE(
                        ABORT,
                        'Ho so dang bi khoa xet duyet'
                    );
                END;
            """)

        conn.commit()


# ==========================================
# 2. KIỂM TRA PHÂN QUYỀN
# ==========================================

@xetduyet_bp.before_request
def kiem_tra_quyen():

    if g.user is None:
        return redirect(url_for("dang_nhap"))

    if g.user["VaiTro"] not in (
        "manager",
        "specialist",
        "approver"
    ):
        abort(403)

    if g.user["MaDonVi"] is None:
        abort(403)


@xetduyet_bp.after_request
def khong_cache(response):

    response.headers["Cache-Control"] = "no-store"

    return response


# ==========================================
# KIỂM TRA HỒ SƠ ĐANG BỊ KHÓA
# ==========================================

def kiem_tra_khoa_ho_so():

    user = getattr(g, "user", None)

    if user is None or user["MaDonVi"] is None:
        return

    endpoint = request.endpoint

    id_hs = (
        request.view_args or {}
    ).get("id_hs")

    if id_hs is None:
        return

    if endpoint == "vipham.quan_ly":
        pass

    elif (
        endpoint == "cancu.quan_ly"
        and request.method == "POST"
        and request.form.get("action") in (
            "luu", "bo"
        )
    ):
        pass

    else:
        return

    with closing(ket_noi()) as conn:

        khoa = conn.execute("""
            SELECT 1
            FROM XETDUYET

            WHERE MaViPham = ?
            AND MaDonVi = ?

            AND TrangThai IN (
                'Chờ xét duyệt',
                'Đã duyệt hồ sơ'
            )
        """, (
            id_hs,
            user["MaDonVi"]
        )).fetchone()

    if khoa:

        return redirect(
            url_for(
                "xetduyet.chi_tiet",
                id_hs=id_hs
            ),
            code=303
        )


# ==========================================
# 3. KIỂM TRA TÍNH ĐẦY ĐỦ CỦA HỒ SƠ
# ==========================================

def kiem_tra_ho_so(conn, hs, ma_don_vi):

    can_cu, can_kiem_tra, ngoai_pham_vi = (
        lay_cancu_bao_cao(
            conn,
            hs,
            ma_don_vi
        )
    )

    loi = []

    # Kiểm tra nội dung

    if not (hs["NoiDung"] or "").strip():

        loi.append(
            "Chưa có nội dung vụ việc."
        )

    # Kiểm tra minh chứng

    if not (hs["MinhChung"] or "").strip():

        loi.append(
            "Chưa ghi thông tin minh chứng."
        )

    # Kiểm tra ngày xảy ra

    if ngay_hop_le(hs["NgayXayRa"]) is None:

        loi.append(
            "Chưa có ngày xảy ra hợp lệ."
        )

    # Kiểm tra căn cứ

    if not can_cu:

        loi.append(
            "Chưa có căn cứ đã lưu "
            "đáp ứng kiểm tra dữ liệu."
        )

    if can_kiem_tra:

        loi.append(
            "Có căn cứ cần rà soát hoặc lưu lại."
        )

    if ngoai_pham_vi:

        loi.append(
            "Có liên kết nguồn "
            "không còn truy cập được."
        )

    # Tạo dấu phiên bản hồ sơ

    nguon = []

    for cc in can_cu:

        vb = conn.execute("""
            SELECT
                MaVanBan,
                SoHieu,
                TenVanBan,
                LoaiVanBan,
                CoQuanBanHanh,
                LoaiKho,
                MaDonVi,
                Nguon,
                NgayHieuLuc,
                NgayHetHieuLuc,
                TrangThai,
                NoiDung

            FROM VANBAN

            WHERE MaVanBan = ?

            AND (
                (
                    LoaiKho = 'chung'
                    AND MaDonVi IS NULL
                )
                OR
                (
                    LoaiKho = 'noibo'
                    AND MaDonVi = ?
                )
            )
        """, (
            cc["MaVanBan"],
            ma_don_vi
        )).fetchone()

        dk = conn.execute("""
            SELECT
                MaDieuKhoan,
                Dieu,
                Khoan,
                Diem,
                NoiDung,
                GhiChu

            FROM DIEUKHOAN

            WHERE MaVanBan = ?

            ORDER BY MaDieuKhoan
        """, (
            cc["MaVanBan"],
        )).fetchall()

        nguon.append({
            "vanban": dict(vb),
            "dieukhoan": [
                dict(d) for d in dk
            ]
        })

    du_lieu = {
        "ho_so": dict(hs),
        "can_cu": can_cu,
        "nguon": nguon
    }

    phien_ban = hashlib.sha256(
        json.dumps(
            du_lieu,
            ensure_ascii=False,
            sort_keys=True
        ).encode("utf-8")
    ).hexdigest()

    return (
        loi,
        can_cu,
        can_kiem_tra,
        phien_ban
    )


# ==========================================
# 4. GHI LỊCH SỬ XÉT DUYỆT
# ==========================================

def ghi_lich_su(
    conn,
    id_hs,
    ma_don_vi,
    lan,
    action,
    y_kien,
    phien
):

    conn.execute("""
        INSERT INTO LICHSU_XETDUYET (
            MaViPham,
            MaDonVi,
            LanTrinh,
            HanhDong,
            MaTaiKhoan,
            HoTenNguoiThucHien,
            YKien,
            PhienBan
        )

        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        id_hs,
        ma_don_vi,
        lan,
        action,
        g.user["MaTaiKhoan"],
        g.user["HoTen"],
        y_kien,
        phien
    ))


# ==========================================
# 5. DANH SÁCH HỒ SƠ THEO ĐƠN VỊ
# ==========================================

@xetduyet_bp.route("/xetduyet")
def danh_sach():

    ma_don_vi = g.user["MaDonVi"]

    bo_loc = request.args.get(
        "trang_thai", ""
    )

    if bo_loc and bo_loc not in TRANG_THAI:
        abort(400)

    with closing(ket_noi()) as conn:

        ds = conn.execute("""
            SELECT
                VP.MaViPham,
                CB.HoTen,
                CB.MaCanBo,
                VP.NgayXayRa,

                COALESCE(
                    X.TrangThai, 'Chưa trình'
                ) AS TrangThaiDuyet,

                COALESCE(
                    X.LanTrinh, 0
                ) AS LanTrinh

            FROM VIPHAM VP

            JOIN CANBO CB
                ON CB.ID = VP.CanBoID
                AND CB.MaDonVi = VP.MaDonVi

            LEFT JOIN XETDUYET X
                ON X.MaViPham = VP.MaViPham
                AND X.MaDonVi = VP.MaDonVi

            WHERE VP.MaDonVi = ?

            AND (
                ? = ''
                OR COALESCE(
                    X.TrangThai, 'Chưa trình'
                ) = ?
            )

            ORDER BY VP.MaViPham DESC
        """, (
            ma_don_vi,
            bo_loc,
            bo_loc
        )).fetchall()

    return render_template(
        "xetduyet.html",
        user=g.user,
        hs=None,
        ds=ds,
        trang_thai=TRANG_THAI,
        bo_loc=bo_loc
    )


# ==========================================
# 6. CHI TIẾT VÀ XỬ LÝ XÉT DUYỆT
# ==========================================

@xetduyet_bp.route(
    "/xetduyet/<int:id_hs>",
    methods=["GET", "POST"]
)
def chi_tiet(id_hs):

    ma_don_vi = g.user["MaDonVi"]

    vai_tro = g.user["VaiTro"]

    thong_bao = None

    with closing(ket_noi()) as conn:

        # Ngăn các thao tác ghi đồng thời
        # làm sai trạng thái xét duyệt.

        conn.execute(
            "BEGIN IMMEDIATE"
            if request.method == "POST"
            else "BEGIN"
        )

        hs = lay_ho_so(
            conn,
            id_hs,
            ma_don_vi
        )

        x = conn.execute("""
            SELECT *
            FROM XETDUYET

            WHERE MaViPham = ?
            AND MaDonVi = ?
        """, (
            id_hs,
            ma_don_vi
        )).fetchone()

        tt = x["TrangThai"] if x else NHAP

        lan = x["LanTrinh"] if x else 0

        loi, can_cu, can_kiem_tra, phien = (
            kiem_tra_ho_so(
                conn,
                hs,
                ma_don_vi
            )
        )

        co_thay_doi = bool(
            x
            and tt in (CHO, DUYET)
            and (
                x["PhienBan"] != phien
                or loi
            )
        )


        # ==================================
        # XỬ LÝ BIỂU MẪU
        # ==================================

        if request.method == "POST":

            action = request.form.get(
                "action", ""
            )

            y_kien = request.form.get(
                "y_kien", ""
            ).strip()


            # KIỂM TRA QUYỀN THAO TÁC

            if action == "trinh":

                if vai_tro not in (
                    "manager",
                    "specialist"
                ):
                    abort(403)

            elif action in (
                "duyet",
                "tra",
                "mo_lai"
            ):

                if vai_tro != "approver":
                    abort(403)

            else:
                abort(400)


            # KIỂM TRA LẦN TRÌNH

            if request.form.get(
                "lan_trinh",
                type=int
            ) != lan:

                abort(409)


            # KIỂM TRA Ý KIẾN VÀ XÁC NHẬN

            if len(y_kien) > 2000:

                thong_bao = (
                    "Ý kiến tối đa 2.000 ký tự."
                )

            elif request.form.get(
                "xac_nhan"
            ) != "1":

                thong_bao = (
                    "Vui lòng xác nhận thao tác."
                )


            # ==============================
            # TRÌNH XÉT DUYỆT
            # ==============================

            elif action == "trinh":

                if tt not in (NHAP, TRA):
                    abort(409)

                if request.form.get(
                    "phien_ban"
                ) != phien:

                    thong_bao = (
                        "Dữ liệu đã đổi. "
                        "Hãy kiểm tra lại."
                    )

                elif loi:

                    thong_bao = (
                        "Hồ sơ chưa đủ thông tin "
                        "để trình."
                    )

                else:

                    lan += 1

                    conn.execute("""
                        INSERT INTO XETDUYET (
                            MaViPham,
                            MaDonVi,
                            TrangThai,
                            LanTrinh,
                            PhienBan,
                            MaNguoiTrinh
                        )

                        VALUES (?, ?, ?, ?, ?, ?)

                        ON CONFLICT (
                            MaViPham, MaDonVi
                        )

                        DO UPDATE SET
                            TrangThai =
                                excluded.TrangThai,

                            LanTrinh =
                                excluded.LanTrinh,

                            PhienBan =
                                excluded.PhienBan,

                            MaNguoiTrinh =
                                excluded.MaNguoiTrinh
                    """, (
                        id_hs,
                        ma_don_vi,
                        CHO,
                        lan,
                        phien,
                        g.user["MaTaiKhoan"]
                    ))

                    ghi_lich_su(
                        conn,
                        id_hs,
                        ma_don_vi,
                        lan,
                        "Trình hồ sơ",
                        y_kien,
                        phien
                    )


            # ==============================
            # DUYỆT / TRẢ LẠI / MỞ LẠI
            # ==============================

            elif action in (
                "duyet",
                "tra",
                "mo_lai"
            ):

                if not x:
                    abort(409)

                # Không cho tự duyệt hồ sơ
                # do chính mình trình.

                if (
                    x["MaNguoiTrinh"]
                    == g.user["MaTaiKhoan"]
                ):
                    abort(403)

                if (
                    action == "mo_lai"
                    and tt != DUYET
                ) or (
                    action in ("duyet", "tra")
                    and tt != CHO
                ):
                    abort(409)

                if not y_kien:

                    thong_bao = (
                        "Vui lòng nhập ý kiến "
                        "xem xét."
                    )

                elif action == "duyet" and (
                    co_thay_doi
                    or loi
                    or request.form.get(
                        "phien_ban"
                    ) != phien
                ):

                    thong_bao = (
                        "Dữ liệu không còn khớp "
                        "lần trình. "
                        "Hãy trả lại hồ sơ."
                    )

                else:

                    tt_moi = (
                        DUYET
                        if action == "duyet"
                        else TRA
                    )

                    nhan = {
                        "duyet": "Duyệt hồ sơ",
                        "tra": "Trả lại bổ sung",
                        "mo_lai": "Mở lại hồ sơ"
                    }[action]

                    conn.execute("""
                        UPDATE XETDUYET

                        SET TrangThai = ?

                        WHERE MaViPham = ?
                        AND MaDonVi = ?
                    """, (
                        tt_moi,
                        id_hs,
                        ma_don_vi
                    ))

                    ghi_lich_su(
                        conn,
                        id_hs,
                        ma_don_vi,
                        lan,
                        nhan,
                        y_kien,
                        x["PhienBan"]
                    )


            # LƯU THAY ĐỔI

            if thong_bao is None:

                conn.commit()

                return redirect(
                    url_for(
                        "xetduyet.chi_tiet",
                        id_hs=id_hs
                    )
                )

            conn.rollback()


        # ==================================
        # LẤY LỊCH SỬ XÉT DUYỆT
        # ==================================

        lich_su = conn.execute("""
            SELECT *
            FROM LICHSU_XETDUYET

            WHERE MaViPham = ?
            AND MaDonVi = ?

            ORDER BY ID DESC
        """, (
            id_hs,
            ma_don_vi
        )).fetchall()


    # ======================================
    # TRẢ DỮ LIỆU VỀ GIAO DIỆN
    # ======================================

    return render_template(
        "xetduyet.html",

        user=g.user,
        hs=hs,

        tt=tt,
        lan=lan,
        phien=phien,

        loi=loi,

        can_cu=can_cu,
        can_kiem_tra=can_kiem_tra,

        co_thay_doi=co_thay_doi,
        lich_su=lich_su,
        thong_bao=thong_bao,

        co_quyen_trinh=(
            vai_tro in (
                "manager",
                "specialist"
            )
            and tt in (NHAP, TRA)
        ),

        co_quyen_duyet=(
            vai_tro == "approver"
            and x is not None
            and x["MaNguoiTrinh"]
                != g.user["MaTaiKhoan"]
        )
    )
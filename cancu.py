
import hashlib
import json
import re
import sqlite3

from contextlib import closing

from flask import (
    Blueprint, render_template, request,
    redirect, url_for, g, abort, make_response
)

from database import ket_noi
from tracuu import lay_ngu_lieu, tim_kiem_ai


cancu_bp = Blueprint("cancu", __name__)


# ==========================================
# 1. KHỞI TẠO BẢNG CĂN CỨ HỒ SƠ
# ==========================================

def khoi_tao_cancu():

    with closing(ket_noi()) as conn:

        conn.executescript("""

            CREATE UNIQUE INDEX IF NOT EXISTS
                idx_vipham_donvi
                ON VIPHAM(MaViPham, MaDonVi);

            CREATE TABLE IF NOT EXISTS CANCU_VIPHAM (

                MaCanCu INTEGER PRIMARY KEY AUTOINCREMENT,

                MaViPham INTEGER NOT NULL,
                MaDonVi INTEGER NOT NULL,
                MaVanBan INTEGER NOT NULL,
                MaDieuKhoan INTEGER,

                SoHieu TEXT NOT NULL,
                TenVanBan TEXT NOT NULL,
                LoaiKho TEXT NOT NULL,

                Dieu TEXT,
                Khoan TEXT,
                Diem TEXT,

                TrichDan TEXT NOT NULL,
                Nguon TEXT,

                NgayHieuLuc TEXT,
                NgayHetHieuLuc TEXT,

                HoSoHash TEXT NOT NULL,

                MaNguoiChon INTEGER NOT NULL,

                NgayLuaChon TEXT NOT NULL
                    DEFAULT CURRENT_TIMESTAMP,

                FOREIGN KEY (MaViPham, MaDonVi)
                    REFERENCES VIPHAM(MaViPham, MaDonVi),

                FOREIGN KEY (MaVanBan)
                    REFERENCES VANBAN(MaVanBan),

                FOREIGN KEY (MaDieuKhoan)
                    REFERENCES DIEUKHOAN(MaDieuKhoan),

                FOREIGN KEY (MaNguoiChon)
                    REFERENCES TAIKHOAN(MaTaiKhoan)
            );


            CREATE UNIQUE INDEX IF NOT EXISTS
                idx_cancu_khong_trung
                ON CANCU_VIPHAM(
                    MaViPham,
                    MaVanBan,
                    COALESCE(MaDieuKhoan, 0)
                );

        """)

        conn.commit()


# ==========================================
# 2. KIỂM TRA PHÂN QUYỀN
# ==========================================

@cancu_bp.before_request
def kiem_tra_quyen():

    if g.user is None:

        return redirect(
            url_for("dang_nhap")
        )

    if g.user["VaiTro"] not in (
        "manager",
        "specialist",
        "approver"
    ):

        abort(403)

    if g.user["MaDonVi"] is None:

        abort(403)


# ==========================================
# 3. LẤY THÔNG TIN HỒ SƠ
# ==========================================

def lay_ho_so(conn, id_hs, ma_don_vi):

    hs = conn.execute("""

        SELECT VP.*,
               CB.HoTen,
               CB.MaCanBo,
               CB.ChucVu

        FROM VIPHAM VP

        JOIN CANBO CB
            ON VP.CanBoID = CB.ID
            AND VP.MaDonVi = CB.MaDonVi

        WHERE VP.MaViPham = ?
        AND VP.MaDonVi = ?

    """, (
        id_hs,
        ma_don_vi
    )).fetchone()

    if hs is None:

        abort(404)

    return hs


# ==========================================
# 4. KIỂM TRA THAY ĐỔI HỒ SƠ
# ==========================================

def ma_phien_ban(hs):

    du_lieu = [
        hs[k] for k in (
            "CanBoID",
            "NoiDung",
            "NgayXayRa",
            "MinhChung"
        )
    ]

    return hashlib.sha256(

        json.dumps(
            du_lieu,
            ensure_ascii=False
        ).encode("utf-8")

    ).hexdigest()


def chuan_hoa(text):

    return (
        (text or "")
        .replace("\r\n", "\n")
        .replace("\r", "\n")
        .strip()
    )


def co_chu(text):

    text = re.sub(
        r"\[Trang\s+\d+\]",
        "",
        text or ""
    )

    text = text.replace(
        "[Không trích xuất được chữ]",
        ""
    )

    return any(c.isalpha() for c in text)


# ==========================================
# 5. LẤY NGUỒN VĂN BẢN HỢP LỆ
# ==========================================

def lay_nguon(conn, ma_vb, ma_dk, ma_don_vi):

    vb = conn.execute("""

        SELECT MaVanBan,
               SoHieu,
               TenVanBan,
               LoaiKho,
               Nguon,
               NgayHieuLuc,
               NgayHetHieuLuc,
               NoiDung

        FROM VANBAN

        WHERE MaVanBan = ?

        AND TrangThai = 'Đã đối chiếu nguồn'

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
        ma_vb,
        ma_don_vi
    )).fetchone()

    if vb is None:

        abort(404)

    nguon = dict(vb)

    nguon.update(
        MaDieuKhoan=None,
        Dieu=None,
        Khoan=None,
        Diem=None
    )

    if ma_dk is not None:

        dk = conn.execute("""

            SELECT MaDieuKhoan,
                   Dieu,
                   Khoan,
                   Diem,
                   NoiDung

            FROM DIEUKHOAN

            WHERE MaDieuKhoan = ?
            AND MaVanBan = ?

        """, (
            ma_dk,
            ma_vb
        )).fetchone()

        if dk is None:

            abort(404)

        nguon.update(dict(dk))

    return nguon


# ==========================================
# 6. QUẢN LÝ CĂN CỨ HỒ SƠ
# ==========================================

@cancu_bp.route(
    "/vipham/<int:id_hs>/cancu",
    methods=["GET", "POST"]
)
def quan_ly(id_hs):

    ma_don_vi = g.user["MaDonVi"]

    co_quyen_sua = g.user["VaiTro"] in (
        "manager",
        "specialist"
    )

    thong_bao = None
    ket_qua = []
    noi_dung = ""

    with closing(ket_noi()) as conn:

        hs = lay_ho_so(
            conn,
            id_hs,
            ma_don_vi
        )

        phien_ban = ma_phien_ban(hs)

        if request.method == "POST":

            action = request.form.get("action")


            # TRA CỨU AI

            if action == "tim":

                noi_dung = request.form.get(
                    "noi_dung", ""
                ).strip()

                if (
                    not noi_dung
                    or len(noi_dung) > 1200
                ):

                    thong_bao = (
                        "Nhập mô tả đã ẩn danh "
                        "từ 1 đến 1.200 ký tự."
                    )

                    noi_dung = noi_dung[:1200]

                else:

                    try:

                        ung_vien = [
                            x for x in
                            lay_ngu_lieu(ma_don_vi)
                            if co_chu(x["TrichDoan"])
                        ]

                        if ung_vien:

                            ket_qua = tim_kiem_ai(
                                noi_dung,
                                ung_vien
                            )

                            if not ket_qua:
                                thong_bao = (
                                    "Chưa tìm thấy đoạn văn bản "
                                    "đủ liên quan trong kho "
                                    "được phép truy cập."
                                )

                        else:

                            thong_bao = (
                                "Chưa có nguồn đủ "
                                "nội dung đã đối chiếu."
                            )

                    except ValueError as e:

                        thong_bao = str(e)

                    except Exception:

                        thong_bao = (
                            "Không thể tra cứu. "
                            "Kiểm tra mô hình AI "
                            "và kho văn bản."
                        )


            # LƯU CĂN CỨ THAM KHẢO

            elif action == "luu":

                if not co_quyen_sua:

                    abort(403)

                ma_vb = request.form.get(
                    "MaVanBan",
                    type=int
                )

                ma_dk = request.form.get(
                    "MaDieuKhoan",
                    type=int
                )

                trich_dan = chuan_hoa(
                    request.form.get("TrichDoan")
                )

                if (
                    ma_vb is None
                    or (
                        request.form.get("MaDieuKhoan")
                        and ma_dk is None
                    )
                ):

                    abort(400)

                if request.form.get(
                    "xac_nhan"
                ) != "1":

                    thong_bao = (
                        "Vui lòng xác nhận "
                        "đã đối chiếu tài liệu gốc."
                    )

                elif (
                    len(trich_dan) > 2000
                    or not co_chu(trich_dan)
                ):

                    thong_bao = (
                        "Trích đoạn không hợp lệ."
                    )

                else:

                    try:

                        conn.execute("BEGIN IMMEDIATE")

                        hs = lay_ho_so(
                            conn,
                            id_hs,
                            ma_don_vi
                        )

                        phien_ban = ma_phien_ban(hs)

                        if request.form.get(
                            "phien_ban"
                        ) != phien_ban:

                            conn.rollback()

                            abort(409)

                        nguon = lay_nguon(
                            conn,
                            ma_vb,
                            ma_dk,
                            ma_don_vi
                        )

                        if trich_dan not in chuan_hoa(
                            nguon["NoiDung"]
                        ):

                            conn.rollback()

                            thong_bao = (
                                "Đoạn trích không còn "
                                "khớp nguồn. "
                                "Hãy tra cứu lại."
                            )

                        else:

                            conn.execute("""

                                INSERT INTO CANCU_VIPHAM (

                                    MaViPham,
                                    MaDonVi,
                                    MaVanBan,
                                    MaDieuKhoan,

                                    SoHieu,
                                    TenVanBan,
                                    LoaiKho,

                                    Dieu,
                                    Khoan,
                                    Diem,
                                    TrichDan,

                                    Nguon,
                                    NgayHieuLuc,
                                    NgayHetHieuLuc,

                                    HoSoHash,
                                    MaNguoiChon
                                )

                                VALUES (
                                    ?, ?, ?, ?,
                                    ?, ?, ?,
                                    ?, ?, ?, ?,
                                    ?, ?, ?,
                                    ?, ?
                                )

                            """, (
                                id_hs,
                                ma_don_vi,
                                ma_vb,
                                ma_dk,

                                nguon["SoHieu"],
                                nguon["TenVanBan"],
                                nguon["LoaiKho"],

                                nguon["Dieu"],
                                nguon["Khoan"],
                                nguon["Diem"],

                                trich_dan,

                                nguon["Nguon"],
                                nguon["NgayHieuLuc"],
                                nguon["NgayHetHieuLuc"],

                                phien_ban,
                                g.user["MaTaiKhoan"]
                            ))

                            conn.commit()

                            return redirect(
                                url_for(
                                    "cancu.quan_ly",
                                    id_hs=id_hs
                                )
                            )

                    except sqlite3.IntegrityError:

                        conn.rollback()

                        thong_bao = (
                            "Nguồn này đã được lưu "
                            "hoặc dữ liệu không hợp lệ."
                        )


            # BỎ LIÊN KẾT CĂN CỨ

            elif action == "bo":

                if not co_quyen_sua:

                    abort(403)

                ma_cc = request.form.get(
                    "MaCanCu",
                    type=int
                )

                if ma_cc is None:

                    abort(400)

                kq = conn.execute("""

                    DELETE FROM CANCU_VIPHAM

                    WHERE MaCanCu = ?
                    AND MaViPham = ?
                    AND MaDonVi = ?

                """, (
                    ma_cc,
                    id_hs,
                    ma_don_vi
                ))

                if kq.rowcount != 1:

                    conn.rollback()

                    abort(404)

                conn.commit()

                return redirect(
                    url_for(
                        "cancu.quan_ly",
                        id_hs=id_hs
                    )
                )

            else:

                abort(400)


        # LẤY DANH SÁCH CĂN CỨ ĐÃ LƯU

        da_luu = conn.execute("""

            SELECT *

            FROM CANCU_VIPHAM

            WHERE MaViPham = ?
            AND MaDonVi = ?

            ORDER BY MaCanCu DESC

        """, (
            id_hs,
            ma_don_vi
        )).fetchall()


    # TRẢ KẾT QUẢ VỀ HTML

    response = make_response(

        render_template(
            "cancu.html",
            user=g.user,
            hs=hs,
            id_hs=id_hs,
            co_quyen_sua=co_quyen_sua,
            phien_ban=phien_ban,
            ket_qua=ket_qua,
            da_luu=da_luu,
            noi_dung=noi_dung,
            thong_bao=thong_bao
        )

    )

    response.headers[
        "Cache-Control"
    ] = "no-store"

    return response


from datetime import date
from contextlib import closing
from pathlib import Path
from io import BytesIO
from zipfile import ZipFile

from flask import (
    Blueprint, render_template, request,
    redirect, url_for, g, abort, send_file
)

from pypdf import PdfReader
from docx import Document
from database import ket_noi


vanban_bp = Blueprint("vanban", __name__)

MAX_FILE_SIZE = 5 * 1024 * 1024

TRANG_THAI = (
    "Chưa kiểm chứng",
    "Đã đối chiếu nguồn",
    "Không sử dụng"
)


# TẠO CƠ SỞ DỮ LIỆU

def khoi_tao_vanban():

    with closing(ket_noi()) as conn:

        conn.executescript("""
            CREATE TABLE IF NOT EXISTS VANBAN (
                MaVanBan INTEGER PRIMARY KEY
                    AUTOINCREMENT,

                SoHieu TEXT NOT NULL,
                TenVanBan TEXT NOT NULL,
                LoaiVanBan TEXT NOT NULL,
                CoQuanBanHanh TEXT,

                NgayHieuLuc TEXT,
                NgayHetHieuLuc TEXT,

                NoiDung TEXT NOT NULL,
                Nguon TEXT,

                LoaiKho TEXT NOT NULL,
                MaDonVi INTEGER,

                TrangThai TEXT NOT NULL
                    DEFAULT 'Chưa kiểm chứng',

                TenFile TEXT,
                DuLieuFile BLOB,

                MaNguoiNhap INTEGER NOT NULL,

                CHECK (
                    (LoaiKho = 'chung'
                     AND MaDonVi IS NULL)
                    OR
                    (LoaiKho = 'noibo'
                     AND MaDonVi IS NOT NULL)
                ),

                FOREIGN KEY (MaDonVi)
                    REFERENCES DONVI(MaDonVi),

                FOREIGN KEY (MaNguoiNhap)
                    REFERENCES TAIKHOAN(MaTaiKhoan)
            );


            CREATE TABLE IF NOT EXISTS DIEUKHOAN (

                MaDieuKhoan INTEGER PRIMARY KEY
                    AUTOINCREMENT,

                MaVanBan INTEGER NOT NULL,

                Dieu TEXT NOT NULL,
                Khoan TEXT,
                Diem TEXT,

                NoiDung TEXT NOT NULL,
                GhiChu TEXT,

                FOREIGN KEY (MaVanBan)
                    REFERENCES VANBAN(MaVanBan)
            );
        """)

        conn.commit()


# KIỂM TRA QUYỀN TRUY CẬP

def pham_vi_truy_cap(kho):

    if kho not in ("chung", "noibo"):
        abort(404)

    vai_tro = g.user["VaiTro"]

    # KHO QUY ĐỊNH CHUNG

    if kho == "chung":

        if vai_tro not in (
            "admin",
            "reg_editor",
            "manager",
            "specialist",
            "approver"
        ):
            abort(403)

        return None, vai_tro == "reg_editor"

    # KHO QUY ĐỊNH NỘI BỘ

    if vai_tro not in (
        "manager",
        "specialist",
        "approver"
    ):
        abort(403)

    if g.user["MaDonVi"] is None:
        abort(403)

    return (
        g.user["MaDonVi"],
        vai_tro == "manager"
    )
def kiem_tra_dang_nhap():

    if g.user is None:
        return redirect(url_for("dang_nhap"))


# ĐỌC NỘI DUNG PDF VÀ WORD

def doc_file(ten_file, du_lieu):

    duoi_file = Path(ten_file).suffix.lower()

    if duoi_file == ".pdf":

        reader = PdfReader(BytesIO(du_lieu))

        if reader.is_encrypted:
            raise ValueError(
                "Không hỗ trợ PDF có mật khẩu."
            )

        if len(reader.pages) > 100:
            raise ValueError(
                "PDF không được vượt quá 100 trang."
            )

        noi_dung = []

        for i, page in enumerate(reader.pages):

            text = page.extract_text() or ""

            noi_dung.append(
                f"[Trang {i + 1}]\n{text}"
            )

        return "\n\n".join(noi_dung)


    elif duoi_file == ".docx":

        with ZipFile(BytesIO(du_lieu)) as file_zip:

            tong_size = sum(
                item.file_size
                for item in file_zip.infolist()
            )

            if tong_size > 30 * 1024 * 1024:

                raise ValueError(
                    "Tệp Word quá lớn sau khi giải nén."
                )

        doc = Document(BytesIO(du_lieu))

        noi_dung = []

        for p in doc.paragraphs:

            if p.text.strip():
                noi_dung.append(p.text)

        for table in doc.tables:

            for row in table.rows:

                noi_dung.append(
                    " | ".join(
                        cell.text for cell in row.cells
                    )
                )

        return "\n".join(noi_dung)

    raise ValueError(
        "Chỉ hỗ trợ file PDF và DOCX."
    )


# DANH SÁCH VĂN BẢN

@vanban_bp.route(
    "/vanban/<kho>",
    methods=["GET", "POST"]
)

def quan_ly(kho):


    if kho == "tatca":

        ma_don_vi, _ = pham_vi_truy_cap("noibo")

        if request.method != "GET":
            abort(403)

        tu_khoa = request.args.get(
            "q", ""
        ).strip()

        tim_kiem = "%" + tu_khoa + "%"

        with closing(ket_noi()) as conn:

            danh_sach = conn.execute("""
                SELECT
                    MaVanBan,
                    SoHieu,
                    TenVanBan,
                    LoaiVanBan,
                    NgayHieuLuc,
                    TrangThai,
                    LoaiKho,
                    MaDonVi

                FROM VANBAN

                WHERE (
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

                AND (
                    TenVanBan LIKE ?
                    OR SoHieu LIKE ?
                    OR NoiDung LIKE ?
                )

                ORDER BY MaVanBan DESC
            """, (
                ma_don_vi,
                tim_kiem,
                tim_kiem,
                tim_kiem
            )).fetchall()

            so_chung = conn.execute("""
                SELECT COUNT(*) AS TongSo
                FROM VANBAN
                WHERE LoaiKho = 'chung'
                AND MaDonVi IS NULL
            """).fetchone()["TongSo"]

            so_noibo = conn.execute("""
                SELECT COUNT(*) AS TongSo
                FROM VANBAN
                WHERE LoaiKho = 'noibo'
                AND MaDonVi = ?
            """, (
                ma_don_vi,
            )).fetchone()["TongSo"]

        return render_template(
            "vanban.html",
            user=g.user,
            kho="tatca",
            co_quyen_sua=False,
            danh_sach=danh_sach,
            tu_khoa=tu_khoa,
            thong_bao=None,
            vb=None,
            so_chung=so_chung,
            so_noibo=so_noibo,
            so_tat_ca=so_chung + so_noibo
        )


    ma_don_vi, co_quyen_sua = pham_vi_truy_cap(kho)

    thong_bao = None

    with closing(ket_noi()) as conn:

        if request.method == "POST":

            if not co_quyen_sua:
                abort(403)

            so_hieu = request.form.get(
                "SoHieu", ""
            ).strip()

            ten_van_ban = request.form.get(
                "TenVanBan", ""
            ).strip()

            loai_van_ban = request.form.get(
                "LoaiVanBan", ""
            ).strip()

            co_quan = request.form.get(
                "CoQuanBanHanh", ""
            ).strip()

            ngay_hieu_luc = request.form.get(
                "NgayHieuLuc", ""
            )

            ngay_het_hieu_luc = request.form.get(
                "NgayHetHieuLuc", ""
            )

            nguon = request.form.get(
                "Nguon", ""
            ).strip()

            noi_dung = request.form.get(
                "NoiDung", ""
            ).strip()

            file = request.files.get("FileVanBan")

            ten_file = None
            du_lieu_file = None

            try:

                if not so_hieu or not ten_van_ban \
                        or not loai_van_ban:

                    raise ValueError(
                        "Vui lòng nhập đủ thông tin bắt buộc."
                    )

                for ngay in (
                    ngay_hieu_luc,
                    ngay_het_hieu_luc
                ):
                    if ngay:
                        date.fromisoformat(ngay)

                if ngay_hieu_luc and ngay_het_hieu_luc:

                    if ngay_het_hieu_luc < ngay_hieu_luc:
                        raise ValueError(
                            "Ngày hết hiệu lực không hợp lệ."
                        )

                if file and file.filename:

                    ten_file = Path(file.filename).name

                    du_lieu_file = file.read(
                        MAX_FILE_SIZE + 1
                    )

                    if len(du_lieu_file) > MAX_FILE_SIZE:

                        raise ValueError(
                            "File không được vượt quá 5 MB."
                        )

                    noi_dung_doc = doc_file(
                        ten_file, du_lieu_file
                    )

                    if not noi_dung:
                        noi_dung = noi_dung_doc

                if not noi_dung.strip():

                    raise ValueError(
                        "Vui lòng nhập nội dung văn bản."
                    )

                if len(noi_dung) > 400000:

                    raise ValueError(
                        "Nội dung văn bản quá dài."
                    )

            except ValueError as e:

                thong_bao = str(e)

            except Exception:

                thong_bao = (
                    "Không thể đọc tài liệu. "
                    "Vui lòng kiểm tra file."
                )

            if thong_bao is None:

                conn.execute("""
                    INSERT INTO VANBAN (
                        SoHieu,
                        TenVanBan,
                        LoaiVanBan,
                        CoQuanBanHanh,
                        NgayHieuLuc,
                        NgayHetHieuLuc,
                        NoiDung,
                        Nguon,
                        LoaiKho,
                        MaDonVi,
                        TenFile,
                        DuLieuFile,
                        MaNguoiNhap
                    )
                    VALUES (
                        ?, ?, ?, ?, ?, ?, ?,
                        ?, ?, ?, ?, ?, ?
                    )
                """, (
                    so_hieu,
                    ten_van_ban,
                    loai_van_ban,
                    co_quan,
                    ngay_hieu_luc or None,
                    ngay_het_hieu_luc or None,
                    noi_dung,
                    nguon,
                    kho,
                    ma_don_vi,
                    ten_file,
                    du_lieu_file,
                    g.user["MaTaiKhoan"]
                ))

                conn.commit()

                return redirect(
                    url_for(
                        "vanban.quan_ly",
                        kho=kho
                    )
                )


        tu_khoa = request.args.get(
            "q", ""
        ).strip()

        tim_kiem = "%" + tu_khoa + "%"

        danh_sach = conn.execute("""
            SELECT MaVanBan,
                   SoHieu,
                   TenVanBan,
                   LoaiVanBan,
                   NgayHieuLuc,
                   TrangThai,
                   LoaiKho,
                   MaDonVi

            FROM VANBAN

            WHERE LoaiKho = ?
            AND MaDonVi IS ?

            AND (
                TenVanBan LIKE ?
                OR SoHieu LIKE ?
                OR NoiDung LIKE ?
            )

            ORDER BY MaVanBan DESC
        """, (
            kho,
            ma_don_vi,
            tim_kiem,
            tim_kiem,
            tim_kiem
        )).fetchall()

    return render_template(
        "vanban.html",
        user=g.user,
        kho=kho,
        co_quyen_sua=co_quyen_sua,
        danh_sach=danh_sach,
        tu_khoa=tu_khoa,
        thong_bao=thong_bao,
        vb=None
    )


# CHI TIẾT VĂN BẢN VÀ ĐIỀU KHOẢN

@vanban_bp.route(
    "/vanban/<kho>/<int:ma_vb>",
    methods=["GET", "POST"]
)
def chi_tiet(kho, ma_vb):

    ma_don_vi, co_quyen_sua = pham_vi_truy_cap(kho)

    thong_bao = None

    with closing(ket_noi()) as conn:

        vb = conn.execute("""
            SELECT *
            FROM VANBAN
            WHERE MaVanBan = ?
            AND LoaiKho = ?
            AND MaDonVi IS ?
        """, (
            ma_vb, kho, ma_don_vi
        )).fetchone()

        if vb is None:
            abort(404)

        if request.method == "POST":

            if not co_quyen_sua:
                abort(403)

            hanh_dong = request.form.get("action")

            if hanh_dong == "cap_nhat":

                trang_thai = request.form.get(
                    "TrangThai"
                )

                if trang_thai not in TRANG_THAI:
                    abort(400)

                conn.execute("""
                    UPDATE VANBAN
                    SET TrangThai = ?
                    WHERE MaVanBan = ?
                    AND LoaiKho = ?
                    AND MaDonVi IS ?
                """, (
                    trang_thai, ma_vb,
                    kho, ma_don_vi
                ))

                conn.commit()

            elif hanh_dong == "them_dieu":

                dieu = request.form.get(
                    "Dieu", ""
                ).strip()

                khoan = request.form.get(
                    "Khoan", ""
                ).strip()

                diem = request.form.get(
                    "Diem", ""
                ).strip()

                noi_dung = request.form.get(
                    "NoiDungDieu", ""
                ).strip()

                ghi_chu = request.form.get(
                    "GhiChu", ""
                ).strip()

                if not dieu or not noi_dung:

                    thong_bao = (
                        "Vui lòng nhập điều và nội dung."
                    )

                else:

                    conn.execute("""
                        INSERT INTO DIEUKHOAN (
                            MaVanBan,
                            Dieu,
                            Khoan,
                            Diem,
                            NoiDung,
                            GhiChu
                        )
                        VALUES (?, ?, ?, ?, ?, ?)
                    """, (
                        ma_vb,
                        dieu,
                        khoan,
                        diem,
                        noi_dung,
                        ghi_chu
                    ))

                    conn.commit()

            else:
                abort(400)

            if thong_bao is None:

                return redirect(
                    url_for(
                        "vanban.chi_tiet",
                        kho=kho,
                        ma_vb=ma_vb
                    )
                )

        dieu_khoan = conn.execute("""
            SELECT *
            FROM DIEUKHOAN
            WHERE MaVanBan = ?
            ORDER BY MaDieuKhoan
        """, (ma_vb,)).fetchall()

    return render_template(
        "vanban.html",
        user=g.user,
        kho=kho,
        co_quyen_sua=co_quyen_sua,
        vb=vb,
        dieu_khoan=dieu_khoan,
        trang_thai=TRANG_THAI,
        thong_bao=thong_bao
    )


# TẢI XUỐNG TỆP GỐC

@vanban_bp.route(
    "/vanban/<kho>/<int:ma_vb>/download"
)
def tai_file(kho, ma_vb):

    ma_don_vi, _ = pham_vi_truy_cap(kho)

    with closing(ket_noi()) as conn:

        file = conn.execute("""
            SELECT TenFile, DuLieuFile
            FROM VANBAN
            WHERE MaVanBan = ?
            AND LoaiKho = ?
            AND MaDonVi IS ?
        """, (
            ma_vb, kho, ma_don_vi
        )).fetchone()

    if file is None or file["DuLieuFile"] is None:
        abort(404)

    response = send_file(
        BytesIO(file["DuLieuFile"]),
        download_name=file["TenFile"],
        mimetype="application/octet-stream",
        as_attachment=True
    )

    response.headers["Cache-Control"] = "no-store"

    return response

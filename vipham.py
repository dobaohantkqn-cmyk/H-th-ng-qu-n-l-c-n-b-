
import sqlite3

from datetime import date
from contextlib import closing
from flask import (
    Blueprint, render_template, request,
    redirect, url_for, g, abort
)

from database import ket_noi


vipham_bp = Blueprint("vipham", __name__)

TRANG_THAI = (
    "Chưa xác minh",
    "Đang xác minh",
    "Chờ xem xét"
)


# TẠO BẢNG HỒ SƠ VI PHẠM

def khoi_tao_vipham():

    with closing(ket_noi()) as conn:

        conn.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS
            idx_canbo_donvi
            ON CANBO(ID, MaDonVi)
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS VIPHAM (
                MaViPham INTEGER PRIMARY KEY AUTOINCREMENT,

                CanBoID INTEGER NOT NULL,
                MaDonVi INTEGER NOT NULL,
                NoiDung TEXT NOT NULL,
                NgayXayRa TEXT,

                NgayGhiNhan TEXT
                    DEFAULT CURRENT_TIMESTAMP,

                MinhChung TEXT,

                TrangThai TEXT NOT NULL
                    DEFAULT 'Chưa xác minh',

                MaNguoiNhap INTEGER NOT NULL,

                FOREIGN KEY (CanBoID, MaDonVi)
                    REFERENCES CANBO(ID, MaDonVi),

                FOREIGN KEY (MaDonVi)
                    REFERENCES DONVI(MaDonVi),

                FOREIGN KEY (MaNguoiNhap)
                    REFERENCES TAIKHOAN(MaTaiKhoan)
            )
        """)

        conn.commit()


# KIỂM TRA QUYỀN TRUY CẬP

@vipham_bp.before_request
def kiem_tra_quyen():

    if g.user is None:
        return redirect(url_for("dang_nhap"))

    if g.user["VaiTro"] not in (
        "manager", "specialist", "approver"
    ):
        abort(403)

    if g.user["MaDonVi"] is None:
        abort(403)


# QUẢN LÝ HỒ SƠ

@vipham_bp.route(
    "/vipham",
    methods=["GET", "POST"]
)
@vipham_bp.route(
    "/vipham/<int:id_hs>/sua",
    methods=["GET", "POST"]
)
def quan_ly(id_hs=None):

    ma_don_vi = g.user["MaDonVi"]

    co_quyen_sua = g.user["VaiTro"] in (
        "manager", "specialist"
    )

    hs = None
    thong_bao = None

    with closing(ket_noi()) as conn:

        # Lấy danh sách cán bộ thuộc đơn vị
        danh_sach_can_bo = conn.execute("""
            SELECT ID, MaCanBo, HoTen, ChucVu
            FROM CANBO
            WHERE MaDonVi = ?
            ORDER BY HoTen
        """, (ma_don_vi,)).fetchall()

        # Lấy hồ sơ cần chỉnh sửa
        if id_hs is not None:

            if not co_quyen_sua:
                abort(403)

            ket_qua = conn.execute("""
                SELECT *
                FROM VIPHAM
                WHERE MaViPham = ?
                AND MaDonVi = ?
            """, (id_hs, ma_don_vi)).fetchone()

            if ket_qua is None:
                abort(404)

            hs = dict(ket_qua)

        # Xử lý biểu mẫu
        if request.method == "POST":

            if not co_quyen_sua:
                abort(403)

            hs = {
                "CanBoID": request.form.get(
                    "CanBoID", type=int
                ),

                "NoiDung": request.form.get(
                    "NoiDung", ""
                ).strip(),

                "NgayXayRa": request.form.get(
                    "NgayXayRa", ""
                ),

                "MinhChung": request.form.get(
                    "MinhChung", ""
                ).strip(),

                "TrangThai": request.form.get(
                    "TrangThai", ""
                )
            }

            # Kiểm tra cán bộ có thuộc đơn vị không
            can_bo = conn.execute("""
                SELECT ID
                FROM CANBO
                WHERE ID = ?
                AND MaDonVi = ?
            """, (
                hs["CanBoID"],
                ma_don_vi
            )).fetchone()

            if can_bo is None:

                thong_bao = "Cán bộ không hợp lệ."

            elif not hs["NoiDung"]:

                thong_bao = (
                    "Vui lòng nhập nội dung vụ việc."
                )

            elif hs["TrangThai"] not in TRANG_THAI:

                thong_bao = "Trạng thái không hợp lệ."

            else:

                try:
                    if hs["NgayXayRa"]:
                        date.fromisoformat(
                            hs["NgayXayRa"]
                        )

                except ValueError:
                    thong_bao = "Ngày không hợp lệ."

            if thong_bao is None:

                du_lieu = (
                    hs["CanBoID"],
                    hs["NoiDung"],
                    hs["NgayXayRa"] or None,
                    hs["MinhChung"],
                    hs["TrangThai"]
                )

                try:

                    # Thêm hồ sơ mới
                    if id_hs is None:

                        conn.execute("""
                            INSERT INTO VIPHAM (
                                CanBoID,
                                NoiDung,
                                NgayXayRa,
                                MinhChung,
                                TrangThai,
                                MaDonVi,
                                MaNguoiNhap
                            )
                            VALUES (?, ?, ?, ?, ?, ?, ?)
                        """, du_lieu + (
                            ma_don_vi,
                            g.user["MaTaiKhoan"]
                        ))

                    # Cập nhật hồ sơ
                    else:

                        conn.execute("""
                            UPDATE VIPHAM
                            SET CanBoID = ?,
                                NoiDung = ?,
                                NgayXayRa = ?,
                                MinhChung = ?,
                                TrangThai = ?
                            WHERE MaViPham = ?
                            AND MaDonVi = ?
                        """, du_lieu + (
                            id_hs,
                            ma_don_vi
                        ))

                    conn.commit()

                    return redirect(
                        url_for("vipham.quan_ly")
                    )

                except sqlite3.IntegrityError:

                    conn.rollback()

                    thong_bao = (
                        "Không thể lưu hồ sơ. "
                        "Vui lòng kiểm tra dữ liệu."
                    )

        # TÌM KIẾM HỒ SƠ

        tu_khoa = request.args.get(
            "q", ""
        ).strip()

        tim_kiem = "%" + tu_khoa + "%"

        danh_sach = conn.execute("""
            SELECT VP.*, CB.HoTen,
                   CB.MaCanBo, CB.ChucVu

            FROM VIPHAM VP

            JOIN CANBO CB
                ON VP.CanBoID = CB.ID
                AND VP.MaDonVi = CB.MaDonVi

            WHERE VP.MaDonVi = ?

            AND (
                CB.HoTen LIKE ?
                OR CB.MaCanBo LIKE ?
                OR VP.NoiDung LIKE ?
            )

            ORDER BY VP.MaViPham DESC
        """, (
            ma_don_vi,
            tim_kiem,
            tim_kiem,
            tim_kiem
        )).fetchall()

    return render_template(
        "vipham.html",
        user=g.user,
        danh_sach=danh_sach,
        danh_sach_can_bo=danh_sach_can_bo,
        hs=hs,
        id_hs=id_hs,
        tu_khoa=tu_khoa,
        thong_bao=thong_bao,
        co_quyen_sua=co_quyen_sua,
        trang_thai=TRANG_THAI
    )

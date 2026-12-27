
import sqlite3

from datetime import date
from contextlib import closing
from flask import (
    Blueprint, render_template, request,
    redirect, url_for, g, abort
)

from database import ket_noi


canbo_bp = Blueprint("canbo", __name__)


# Tạo bảng CANBO
def khoi_tao_canbo():

    with closing(ket_noi()) as conn:

        conn.execute("""
            CREATE TABLE IF NOT EXISTS CANBO (
                ID INTEGER PRIMARY KEY AUTOINCREMENT,
                MaCanBo TEXT NOT NULL,
                HoTen TEXT NOT NULL,
                NgaySinh TEXT,
                ChucVu TEXT NOT NULL,
                NgayCongTac TEXT,
                TrangThai TEXT NOT NULL
                    DEFAULT 'Đang công tác',
                MaDonVi INTEGER NOT NULL,

                UNIQUE (MaDonVi, MaCanBo),

                FOREIGN KEY (MaDonVi)
                    REFERENCES DONVI(MaDonVi)
            )
        """)

        conn.commit()


# Kiểm tra quyền trước khi truy cập
@canbo_bp.before_request
def kiem_tra_quyen():

    if g.user is None:
        return redirect(url_for("dang_nhap"))

    if g.user["VaiTro"] not in (
        "manager", "specialist", "approver"
    ):
        abort(403)

    if g.user["MaDonVi"] is None:
        abort(403)


# Quản lý cán bộ
@canbo_bp.route(
    "/canbo",
    methods=["GET", "POST"]
)
@canbo_bp.route(
    "/canbo/<int:id_cb>/sua",
    methods=["GET", "POST"]
)
def quan_ly(id_cb=None):

    ma_don_vi = g.user["MaDonVi"]

    co_quyen_sua = g.user["VaiTro"] in (
        "manager", "specialist"
    )

    thong_bao = None
    cb = None

    with closing(ket_noi()) as conn:

        # Tìm cán bộ cần chỉnh sửa
        if id_cb is not None:

            if not co_quyen_sua:
                abort(403)

            ket_qua = conn.execute("""
                SELECT * FROM CANBO
                WHERE ID = ?
                AND MaDonVi = ?
            """, (id_cb, ma_don_vi)).fetchone()

            if ket_qua is None:
                abort(404)

            cb = dict(ket_qua)

        # Xử lý thêm hoặc sửa cán bộ
        if request.method == "POST":

            if not co_quyen_sua:
                abort(403)

            cb = {
                "MaCanBo": request.form.get(
                    "MaCanBo", ""
                ).strip(),

                "HoTen": request.form.get(
                    "HoTen", ""
                ).strip(),

                "NgaySinh": request.form.get(
                    "NgaySinh", ""
                ),

                "ChucVu": request.form.get(
                    "ChucVu", ""
                ).strip(),

                "NgayCongTac": request.form.get(
                    "NgayCongTac", ""
                ),

                "TrangThai": request.form.get(
                    "TrangThai", ""
                )
            }

            if not cb["MaCanBo"] or not cb["HoTen"] \
                    or not cb["ChucVu"]:

                thong_bao = (
                    "Vui lòng nhập đầy đủ "
                    "mã cán bộ, họ tên và chức vụ."
                )

            elif cb["TrangThai"] not in (
                "Đang công tác",
                "Tạm nghỉ",
                "Đã nghỉ công tác"
            ):

                thong_bao = "Trạng thái không hợp lệ."

            else:

                try:
                    for truong in (
                        "NgaySinh", "NgayCongTac"
                    ):
                        if cb[truong]:
                            date.fromisoformat(
                                cb[truong]
                            )

                except ValueError:
                    thong_bao = (
                        "Ngày tháng không hợp lệ."
                    )

            if thong_bao is None:

                du_lieu = (
                    cb["MaCanBo"],
                    cb["HoTen"],
                    cb["NgaySinh"] or None,
                    cb["ChucVu"],
                    cb["NgayCongTac"] or None,
                    cb["TrangThai"]
                )

                try:

                    # Thêm cán bộ mới
                    if id_cb is None:

                        conn.execute("""
                            INSERT INTO CANBO (
                                MaCanBo,
                                HoTen,
                                NgaySinh,
                                ChucVu,
                                NgayCongTac,
                                TrangThai,
                                MaDonVi
                            )
                            VALUES (?, ?, ?, ?, ?, ?, ?)
                        """, du_lieu + (ma_don_vi,))

                    # Cập nhật cán bộ
                    else:

                        conn.execute("""
                            UPDATE CANBO
                            SET MaCanBo = ?,
                                HoTen = ?,
                                NgaySinh = ?,
                                ChucVu = ?,
                                NgayCongTac = ?,
                                TrangThai = ?
                            WHERE ID = ?
                            AND MaDonVi = ?
                        """, du_lieu + (
                            id_cb, ma_don_vi
                        ))

                    conn.commit()

                    return redirect(
                        url_for("canbo.quan_ly")
                    )

                except sqlite3.IntegrityError:

                    conn.rollback()

                    thong_bao = (
                        "Mã cán bộ đã tồn tại "
                        "hoặc dữ liệu không hợp lệ."
                    )

        # Chức năng tìm kiếm
        tu_khoa = request.args.get("q", "").strip()

        tim_kiem = "%" + tu_khoa + "%"

        danh_sach = conn.execute("""
            SELECT * FROM CANBO
            WHERE MaDonVi = ?
            AND (
                MaCanBo LIKE ?
                OR HoTen LIKE ?
                OR ChucVu LIKE ?
            )
            ORDER BY HoTen
        """, (
            ma_don_vi,
            tim_kiem,
            tim_kiem,
            tim_kiem
        )).fetchall()

    return render_template(
        "canbo.html",
        user=g.user,
        danh_sach=danh_sach,
        cb=cb,
        id_cb=id_cb,
        tu_khoa=tu_khoa,
        thong_bao=thong_bao,
        co_quyen_sua=co_quyen_sua
    )

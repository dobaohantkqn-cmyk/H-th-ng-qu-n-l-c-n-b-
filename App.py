
import os
import secrets

from flask import (
    Flask, render_template, request,
    redirect, url_for, session, g, abort
)

from flask_wtf.csrf import CSRFProtect
from werkzeug.security import check_password_hash
from contextlib import closing
from database import ket_noi, khoi_tao
from canbo import canbo_bp, khoi_tao_canbo
from vipham import vipham_bp, khoi_tao_vipham
from vanban import vanban_bp, khoi_tao_vanban
from tracuu import tracuu_bp
from cancu import cancu_bp, khoi_tao_cancu
from baocao import baocao_bp
from xetduyet import (
    xetduyet_bp,
    khoi_tao_xetduyet,
    kiem_tra_khoa_ho_so
)
app = Flask(__name__)

app.secret_key = (
    os.environ.get("SECRET_KEY")
    or secrets.token_hex(32)
)

app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

CSRFProtect(app)

khoi_tao()
khoi_tao_canbo()
khoi_tao_vipham()
khoi_tao_vanban()
khoi_tao_cancu()
khoi_tao_xetduyet()
app.register_blueprint(canbo_bp)
app.register_blueprint(vipham_bp)
app.register_blueprint(vanban_bp)
app.register_blueprint(tracuu_bp)
app.register_blueprint(cancu_bp)
app.register_blueprint(baocao_bp)
app.register_blueprint(xetduyet_bp)
# KIỂM TRA NGƯỜI DÙNG HIỆN TẠI

@app.before_request
def kiem_tra_tai_khoan():

    ma_tai_khoan = session.get("ma_tai_khoan")

    g.user = None

    if ma_tai_khoan is not None:

        with closing(ket_noi()) as conn:

            g.user = conn.execute("""
                SELECT TK.*, DV.TenDonVi, DV.CapUy
                FROM TAIKHOAN TK
                LEFT JOIN DONVI DV
                    ON TK.MaDonVi = DV.MaDonVi
                WHERE TK.MaTaiKhoan = ?
                    AND TK.TrangThai = 1
            """, (ma_tai_khoan,)).fetchone()

        if g.user is None:
            session.clear()

app.before_request(kiem_tra_khoa_ho_so)


# TRANG CHỦ

@app.route("/")
def trang_chu():

    if g.user is None:
        return redirect(url_for("dang_nhap"))

    return redirect(url_for("dashboard"))


# CHỨC NĂNG ĐĂNG NHẬP

@app.route("/login", methods=["GET", "POST"])
def dang_nhap():

    thong_bao = None

    if request.method == "POST":

        ten_dang_nhap = request.form["username"].strip()
        mat_khau = request.form["password"]

        with closing(ket_noi()) as conn:

            user = conn.execute("""
                SELECT * FROM TAIKHOAN
                WHERE TenDangNhap = ?
                    AND TrangThai = 1
            """, (ten_dang_nhap,)).fetchone()

        if user and check_password_hash(
            user["MatKhauHash"], mat_khau
        ):

            session.clear()

            session["ma_tai_khoan"] = user["MaTaiKhoan"]

            return redirect(url_for("dashboard"))

        thong_bao = "Tên đăng nhập hoặc mật khẩu không đúng."

    return render_template(
        "login.html",
        thong_bao=thong_bao
    )


# TRANG TỔNG QUAN


# TRANG TỔNG QUAN

@app.route("/dashboard")
def dashboard():

    if g.user is None:
        return redirect(url_for("dang_nhap"))

    if g.user["VaiTro"] == "reg_editor":
        return redirect(
            url_for("vanban.quan_ly", kho="chung")
        )

    danh_sach_don_vi = []
    so_can_bo = 0
    so_vi_pham = 0
    so_cho_xem_xet = 0

    # TÀI KHOẢN QUẢN TRỊ KỸ THUẬT

    if g.user["VaiTro"] == "admin":

        with closing(ket_noi()) as conn:

            danh_sach_don_vi = conn.execute("""
                SELECT *
                FROM DONVI
                ORDER BY MaDonVi
            """).fetchall()

    # TÀI KHOẢN THUỘC ĐƠN VỊ

    elif (
        g.user["VaiTro"] in (
            "manager",
            "specialist",
            "approver"
        )
        and g.user["MaDonVi"] is not None
    ):

        ma_don_vi = g.user["MaDonVi"]

        with closing(ket_noi()) as conn:

            # Đếm số lượng cán bộ

            ket_qua = conn.execute("""
                SELECT COUNT(*) AS TongSo
                FROM CANBO
                WHERE MaDonVi = ?
            """, (ma_don_vi,)).fetchone()

            so_can_bo = ket_qua["TongSo"]

            # Đếm số lượng hồ sơ vi phạm

            ket_qua_vp = conn.execute("""
                SELECT
                    COUNT(*) AS TongSo,

                    SUM(
                        CASE
                            WHEN TrangThai = 'Chờ xem xét'
                            THEN 1
                            ELSE 0
                        END
                    ) AS ChoXemXet

                FROM VIPHAM

                WHERE MaDonVi = ?
            """, (ma_don_vi,)).fetchone()

            so_vi_pham = ket_qua_vp["TongSo"]

            so_cho_xem_xet = (
                ket_qua_vp["ChoXemXet"] or 0
            )

    else:

        abort(403)

    return render_template(
        "dashboard.html",
        user=g.user,
        danh_sach_don_vi=danh_sach_don_vi,
        so_can_bo=so_can_bo,
        so_vi_pham=so_vi_pham,
        so_cho_xem_xet=so_cho_xem_xet
    )


# KIỂM TRA QUYỀN TRUY CẬP ĐƠN VỊ

@app.route("/donvi/<int:ma_don_vi>")
def xem_don_vi(ma_don_vi):

    if g.user is None:
        return redirect(url_for("dang_nhap"))

    if g.user["VaiTro"] not in (
        "manager", "specialist", "approver"
    ):
        abort(403)

    if g.user["MaDonVi"] != ma_don_vi:
        abort(403)

    return "Bạn được phép truy cập không gian đơn vị này."


# CHỨC NĂNG ĐĂNG XUẤT

@app.route("/logout", methods=["POST"])
def dang_xuat():

    session.clear()

    return redirect(url_for("dang_nhap"))


# KHỞI CHẠY WEBSITE

if __name__ == "__main__":

    app.run(
        host="127.0.0.1",
        port=5000,
        debug=False
    )

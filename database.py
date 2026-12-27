
import sqlite3
from pathlib import Path
from getpass import getpass
from contextlib import closing
from werkzeug.security import generate_password_hash

DB_PATH = Path(__file__).parent / "database.db"


def ket_noi():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def khoi_tao():
    with closing(ket_noi()) as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS DONVI (
                MaDonVi INTEGER PRIMARY KEY,
                TenDonVi TEXT NOT NULL,
                CapUy TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS TAIKHOAN (
                MaTaiKhoan INTEGER PRIMARY KEY AUTOINCREMENT,
                TenDangNhap TEXT UNIQUE NOT NULL,
                MatKhauHash TEXT NOT NULL,
                HoTen TEXT NOT NULL,
                VaiTro TEXT NOT NULL,
                MaDonVi INTEGER,
                TrangThai INTEGER DEFAULT 1,
                FOREIGN KEY (MaDonVi)
                    REFERENCES DONVI(MaDonVi)
            );
        """)
        conn.commit()


def tao_du_lieu_mau():
    mat_khau = getpass("Nhap mat khau dung thu: ")

    if len(mat_khau) < 12:
        print("Mat khau can it nhat 12 ky tu.")
        return

    don_vi = [
        (1, "Thành ủy A", "Thành ủy"),
        (2, "Thành ủy B", "Thành ủy"),
        (3, "Đảng ủy A", "Đảng ủy"),
        (4, "Chi ủy A", "Chi ủy")
    ]

    tai_khoan = [
        ("admin", "Quản trị kỹ thuật", "admin", None),
        ("thanhuy1", "Quản lý Thành ủy A", "manager", 1),
        ("thanhuy2", "Quản lý Thành ủy B", "manager", 2),
        ("danguy1", "Quản lý Đảng ủy A", "manager", 3),
        ("chiuy1", "Quản lý Chi ủy A", "manager", 4)
    ]

    with closing(ket_noi()) as conn:
        conn.executemany("""
            INSERT OR IGNORE INTO DONVI
            VALUES (?, ?, ?)
        """, don_vi)

        for ten, ho_ten, vai_tro, ma_don_vi in tai_khoan:
            conn.execute("""
                INSERT OR IGNORE INTO TAIKHOAN
                (TenDangNhap, MatKhauHash, HoTen,
                 VaiTro, MaDonVi)
                VALUES (?, ?, ?, ?, ?)
            """, (
                ten,
                generate_password_hash(mat_khau),
                ho_ten,
                vai_tro,
                ma_don_vi
            ))

        conn.commit()

    print("Da khoi tao du lieu mau thanh cong!")


if __name__ == "__main__":
    khoi_tao()
    tao_du_lieu_mau()

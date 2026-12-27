
from database import ket_noi
from werkzeug.security import generate_password_hash
from getpass import getpass
from contextlib import closing

mat_khau = getpass("Nhap mat khau bien tap vien: ")

if len(mat_khau) < 12:

    print("Mat khau can it nhat 12 ky tu.")

else:

    with closing(ket_noi()) as conn:

        cursor = conn.execute("""
            INSERT OR IGNORE INTO TAIKHOAN (
                TenDangNhap,
                MatKhauHash,
                HoTen,
                VaiTro,
                MaDonVi
            )
            VALUES (?, ?, ?, ?, ?)
        """, (
            "bientap",
            generate_password_hash(mat_khau),
            "Biên tập viên văn bản",
            "reg_editor",
            None
        ))

        conn.commit()

        if cursor.rowcount == 1:
            print("Da tao tai khoan bien tap!")
        else:
            print("Tai khoan da ton tai.")

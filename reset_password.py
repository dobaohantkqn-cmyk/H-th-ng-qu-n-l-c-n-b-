
from database import ket_noi
from werkzeug.security import generate_password_hash
from getpass import getpass

mat_khau_moi = getpass("Nhap mat khau moi: ")

if len(mat_khau_moi) < 12:
    print("Mat khau can it nhat 12 ky tu.")
else:
    conn = ket_noi()

    conn.execute("""
        UPDATE TAIKHOAN
        SET MatKhauHash = ?
        WHERE TenDangNhap IN (
            'admin', 'thanhuy1', 'thanhuy2',
            'danguy1', 'chiuy1'
        )
    """, (generate_password_hash(mat_khau_moi),))

    conn.commit()
    conn.close()

    print("Dat lai mat khau thanh cong!")

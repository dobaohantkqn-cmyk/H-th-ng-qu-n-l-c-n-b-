import re

from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from io import BytesIO

from flask import (
    Blueprint, g, redirect,
    url_for, abort, send_file
)

from docx import Document
from docx.shared import Cm, Pt
from docx.enum.text import WD_ALIGN_PARAGRAPH

from database import ket_noi

from cancu import (
    lay_ho_so,
    ma_phien_ban,
    chuan_hoa
)


baocao_bp = Blueprint("baocao", __name__)


# ==========================================
# 1. KIỂM TRA QUYỀN TRUY CẬP
# ==========================================

@baocao_bp.before_request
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
# 2. CÁC HÀM HỖ TRỢ
# ==========================================

def hien_thi(gia_tri):

    if gia_tri is None or not str(gia_tri).strip():

        return "Chưa ghi nhận"

    # Loại bỏ ký tự không hợp lệ trong Word/XML

    return re.sub(
        r"[^\x09\x0A\x0D\x20-\uD7FF\uE000-\uFFFD\U00010000-\U0010FFFF]",
        "",
        str(gia_tri)
    )


def ngay_hop_le(gia_tri):

    try:

        return date.fromisoformat(gia_tri)

    except (ValueError, TypeError):

        return None


# XÁC ĐỊNH VỊ TRÍ ĐIỀU KHOẢN

def vi_tri_dieu_khoan(cc):

    if cc["MaDieuKhoan"] is None:

        return (
            "Trích đoạn toàn văn, "
            "chưa xác định điều khoản"
        )

    vi_tri = "Điều " + hien_thi(cc["Dieu"])

    if cc["Khoan"]:

        vi_tri += ", khoản " + hien_thi(cc["Khoan"])

    if cc["Diem"]:

        vi_tri += ", điểm " + hien_thi(cc["Diem"])

    return vi_tri


# ==========================================
# 3. KIỂM TRA CĂN CỨ ĐÃ LƯU
# ==========================================

def lay_cancu_bao_cao(conn, hs, ma_don_vi):

    da_luu = conn.execute("""
        SELECT *

        FROM CANCU_VIPHAM

        WHERE MaViPham = ?
        AND MaDonVi = ?

        ORDER BY MaCanCu

    """, (
        hs["MaViPham"],
        ma_don_vi
    )).fetchall()


    phien_ban = ma_phien_ban(hs)

    ngay_xay_ra = ngay_hop_le(
        hs["NgayXayRa"]
    )

    phu_hop = []

    can_kiem_tra = []

    khong_truy_cap = 0


    for row in da_luu:

        cc = dict(row)


        # CHỈ LẤY VĂN BẢN TRONG PHẠM VI
        # ĐƯỢC PHÉP TRUY CẬP

        vb = conn.execute("""
            SELECT
                MaVanBan,
                SoHieu,
                TenVanBan,
                LoaiKho,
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


        # KHÔNG XUẤT NGUỒN NGOÀI ĐƠN VỊ

        if vb is None:

            khong_truy_cap += 1

            continue


        ly_do = []


        # KIỂM TRA HỒ SƠ CÓ THAY ĐỔI KHÔNG

        if cc["HoSoHash"] != phien_ban:

            ly_do.append(
                "Nội dung hồ sơ đã thay đổi."
            )


        # KIỂM TRA TRẠNG THÁI KIỂM CHỨNG

        if vb["TrangThai"] != "Đã đối chiếu nguồn":

            ly_do.append(
                "Nguồn hiện chưa ở trạng thái "
                "đã đối chiếu."
            )


        # KIỂM TRA NGUỒN VĂN BẢN

        if not (vb["Nguon"] or "").strip():

            ly_do.append(
                "Nguồn văn bản chưa được ghi nhận."
            )


        # KIỂM TRA THÔNG TIN VĂN BẢN
        # CÓ THAY ĐỔI SO VỚI LÚC LƯU KHÔNG

        for truong in (
            "SoHieu",
            "TenVanBan",
            "LoaiKho",
            "Nguon",
            "NgayHieuLuc",
            "NgayHetHieuLuc"
        ):

            if (cc[truong] or "") != (vb[truong] or ""):

                ly_do.append(
                    "Thông tin văn bản đã thay đổi."
                )

                break


        noi_dung_nguon = vb["NoiDung"]


        # KIỂM TRA ĐIỀU KHOẢN GỐC

        if cc["MaDieuKhoan"] is not None:

            dk = conn.execute("""
                SELECT
                    Dieu,
                    Khoan,
                    Diem,
                    NoiDung

                FROM DIEUKHOAN

                WHERE MaDieuKhoan = ?
                AND MaVanBan = ?

            """, (
                cc["MaDieuKhoan"],
                cc["MaVanBan"]
            )).fetchone()

            if dk is None:

                noi_dung_nguon = ""

                ly_do.append(
                    "Không còn tìm thấy điều khoản gốc."
                )

            else:

                noi_dung_nguon = dk["NoiDung"]

                for truong in (
                    "Dieu",
                    "Khoan",
                    "Diem"
                ):

                    if (cc[truong] or "") != (dk[truong] or ""):

                        ly_do.append(
                            "Vị trí điều khoản đã thay đổi."
                        )

                        break


        # KIỂM TRA TRÍCH DẪN

        trich_dan = chuan_hoa(
            cc["TrichDan"]
        )

        if (
            not trich_dan
            or trich_dan not in chuan_hoa(noi_dung_nguon)
        ):

            ly_do.append(
                "Trích đoạn không còn khớp với nguồn."
            )


        # KIỂM TRA NGÀY HIỆU LỰC GHI NHẬN
        # Không phải xác minh hiệu lực pháp lý

        ngay_hl = ngay_hop_le(
            vb["NgayHieuLuc"]
        )

        ngay_het_hl = ngay_hop_le(
            vb["NgayHetHieuLuc"]
        )


        if ngay_xay_ra is None:

            ly_do.append(
                "Chưa xác định ngày xảy ra sự việc."
            )


        if ngay_hl is None:

            ly_do.append(
                "Chưa xác định ngày hiệu lực."
            )


        if vb["NgayHetHieuLuc"] and ngay_het_hl is None:

            ly_do.append(
                "Ngày hết hiệu lực ghi nhận không hợp lệ."
            )


        if (
            ngay_hl
            and ngay_het_hl
            and ngay_het_hl <= ngay_hl
        ):

            ly_do.append(
                "Khoảng ngày hiệu lực cần kiểm tra lại."
            )


        if (
            ngay_xay_ra
            and ngay_hl
            and ngay_xay_ra < ngay_hl
        ):

            ly_do.append(
                "Sự việc trước ngày hiệu lực ghi nhận."
            )


        if (
            ngay_xay_ra
            and ngay_het_hl
            and ngay_xay_ra >= ngay_het_hl
        ):

            ly_do.append(
                "Sự việc từ ngày hết hiệu lực "
                "ghi nhận trở đi."
            )


        # PHÂN LOẠI CĂN CỨ

        if ly_do:

            can_kiem_tra.append({

                "MaCanCu": cc["MaCanCu"],

                "SoHieu": vb["SoHieu"],

                "LyDo": ly_do

            })

        else:

            phu_hop.append(cc)


    return phu_hop, can_kiem_tra, khong_truy_cap


# ==========================================
# 4. TẠO FILE WORD
# ==========================================

def tao_bao_cao(
    hs,
    don_vi,
    can_cu,
    can_kiem_tra,
    khong_truy_cap,
    nguoi_xuat
):

    doc = Document()

    section = doc.sections[0]


    # ======================================
    # THIẾT LẬP KHỔ GIẤY VÀ FONT CHỮ
    # ======================================

    section.page_width = Cm(21)

    section.page_height = Cm(29.7)

    section.top_margin = Cm(2)

    section.bottom_margin = Cm(2)

    section.left_margin = Cm(3)

    section.right_margin = Cm(2)


    normal = doc.styles["Normal"]

    normal.font.name = "Times New Roman"

    normal.font.size = Pt(13)

    normal.paragraph_format.space_after = Pt(6)

    normal.paragraph_format.line_spacing = 1.2


    for ten_style in (
        "Heading 1",
        "Heading 2"
    ):

        doc.styles[ten_style].font.name = "Times New Roman"

        doc.styles[ten_style].font.size = Pt(14)


    # ======================================
    # TIÊU ĐỀ BÁO CÁO
    # ======================================

    p = doc.add_paragraph()

    p.alignment = WD_ALIGN_PARAGRAPH.CENTER

    p.add_run(
        "DỰ THẢO - TÀI LIỆU NỘI BỘ"
    ).bold = True


    p = doc.add_paragraph()

    p.alignment = WD_ALIGN_PARAGRAPH.CENTER

    run = p.add_run(
        "BÁO CÁO TỔNG HỢP HỒ SƠ VỤ VIỆC"
    )

    run.bold = True

    run.font.size = Pt(16)


    # THÔNG TIN XUẤT BÁO CÁO

    thoi_gian = datetime.now(
        timezone(timedelta(hours=7))
    ).strftime("%d/%m/%Y %H:%M")


    doc.add_paragraph(
        "Đơn vị: " + hien_thi(don_vi)
    )

    doc.add_paragraph(
        "Mã hồ sơ: HS"
        + f'{hs["MaViPham"]:04d}'
    )

    doc.add_paragraph(
        "Ngày giờ xuất (UTC+7): "
        + thoi_gian
    )

    doc.add_paragraph(
        "Người xuất: "
        + hien_thi(nguoi_xuat)
    )


    doc.add_paragraph(
        "Tài liệu tổng hợp thông tin "
        "đang được ghi nhận, không phải "
        "quyết định xử lý hoặc kết luận vi phạm."
    )


    # ======================================
    # I. THÔNG TIN HỒ SƠ
    # ======================================

    doc.add_heading(
        "I. Thông tin hồ sơ",
        level=1
    )


    table = doc.add_table(
        rows=0,
        cols=2
    )

    table.style = "Table Grid"


    for nhan, gia_tri in (

        ("Họ và tên", hs["HoTen"]),

        ("Mã cán bộ", hs["MaCanBo"]),

        ("Chức vụ", hs["ChucVu"]),

        ("Ngày xảy ra", hs["NgayXayRa"]),

        ("Ngày ghi nhận (UTC)", hs["NgayGhiNhan"]),

        ("Trạng thái hồ sơ", hs["TrangThai"])

    ):

        cells = table.add_row().cells

        cells[0].text = nhan

        cells[1].text = hien_thi(gia_tri)


    # ======================================
    # II. NỘI DUNG VỤ VIỆC
    # ======================================

    doc.add_heading(
        "II. Nội dung được phản ánh",
        level=1
    )

    doc.add_paragraph(
        hien_thi(hs["NoiDung"])
    )


    # ======================================
    # III. THÔNG TIN MINH CHỨNG
    # ======================================

    doc.add_heading(
        "III. Thông tin minh chứng",
        level=1
    )

    doc.add_paragraph(
        hien_thi(hs["MinhChung"])
    )

    doc.add_paragraph(
        "Thông tin minh chứng được chép từ hồ sơ, "
        "chưa mặc nhiên được coi là đã xác minh."
    )


    # ======================================
    # IV. CÁC QUY ĐỊNH LIÊN QUAN
    # ======================================

    doc.add_heading(
        "IV. Quy định liên quan đã lựa chọn",
        level=1
    )

    doc.add_paragraph(
        "Các trích đoạn dưới đây đã được "
        "người dùng lựa chọn và còn khớp "
        "dữ liệu nguồn khi xuất. Cần kiểm tra "
        "phạm vi áp dụng và hiệu lực pháp lý thực tế."
    )


    if not can_cu:

        doc.add_paragraph(
            "Chưa có căn cứ đã lưu "
            "đáp ứng các kiểm tra dữ liệu."
        )


    for i, cc in enumerate(can_cu, start=1):

        doc.add_heading(

            f'{i}. {hien_thi(cc["SoHieu"])} - '
            + hien_thi(cc["TenVanBan"]),

            level=2

        )


        loai_kho = (

            "Kho quy định chung"

            if cc["LoaiKho"] == "chung"

            else "Quy định nội bộ"

        )


        doc.add_paragraph(
            "Phạm vi kho: " + loai_kho
        )


        doc.add_paragraph(
            "Vị trí: "
            + vi_tri_dieu_khoan(cc)
        )


        doc.add_paragraph(
            "Nguồn: "
            + hien_thi(cc["Nguon"])
        )


        doc.add_paragraph(
            "Ngày hiệu lực ghi nhận: "
            + hien_thi(cc["NgayHieuLuc"])
        )


        doc.add_paragraph(
            "Ngày hết hiệu lực ghi nhận: "
            + hien_thi(cc["NgayHetHieuLuc"])
        )


        doc.add_paragraph(
            "Trích đoạn đã lưu:"
        )


        doc.add_paragraph(
            hien_thi(cc["TrichDan"])
        )


        doc.add_paragraph(
            "Ngày lưu căn cứ (UTC): "
            + hien_thi(cc["NgayLuaChon"])
        )


    # ======================================
    # V. CĂN CỨ CẦN RÀ SOÁT
    # ======================================

    doc.add_heading(
        "V. Căn cứ cần rà soát lại",
        level=1
    )


    if not can_kiem_tra and not khong_truy_cap:

        doc.add_paragraph(
            "Không phát hiện liên kết cần rà soát "
            "trong các kiểm tra tự động."
        )


    for cc in can_kiem_tra:

        doc.add_paragraph(

            f'Mã căn cứ {cc["MaCanCu"]} - '

            + hien_thi(cc["SoHieu"])

            + ": "

            + " ".join(cc["LyDo"])

        )


    if khong_truy_cap:

        doc.add_paragraph(

            f"{khong_truy_cap} nguồn không còn "
            "trong phạm vi truy cập hoặc không "
            "còn tồn tại; đã loại khỏi báo cáo."

        )


    # ======================================
    # VI. NHẬN XÉT VÀ Ý KIẾN XEM XÉT
    # ======================================

    doc.add_heading(
        "VI. Nhận xét và ý kiến xem xét",
        level=1
    )


    doc.add_paragraph(
        "Kết quả xác minh: "
        "Chưa ghi nhận trong báo cáo này."
    )


    doc.add_paragraph(
        "Ý kiến của người có thẩm quyền: "
        "................................"
    )


    doc.add_paragraph(
        "................................................................................"
    )


    doc.add_paragraph(
        "Chưa có quyết định xử lý trong báo cáo này. "
        "Không tự động đề xuất hình thức kỷ luật."
    )


    # ======================================
    # CHÂN TRANG
    # ======================================

    footer = section.footer.paragraphs[0]

    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER

    footer.add_run(
        "DỰ THẢO - Chỉ sử dụng trong phạm vi có thẩm quyền"
    ).italic = True


    # ======================================
    # LƯU FILE WORD VÀO BỘ NHỚ
    # ======================================

    buffer = BytesIO()

    doc.save(buffer)

    buffer.seek(0)

    return buffer


# ==========================================
# 5. CHỨC NĂNG XUẤT FILE WORD
# ==========================================

@baocao_bp.route(
    "/vipham/<int:id_hs>/word",
    methods=["POST"]
)
def xuat_word(id_hs):

    ma_don_vi = g.user["MaDonVi"]


    with closing(ket_noi()) as conn:

        # Đọc hồ sơ và căn cứ trong cùng
        # một giao dịch đọc dữ liệu.

        conn.execute("BEGIN")


        # LẤY HỒ SƠ THUỘC ĐƠN VỊ

        hs = lay_ho_so(
            conn,
            id_hs,
            ma_don_vi
        )


        # LẤY CÁC CĂN CỨ ĐÃ LƯU

        can_cu, can_kiem_tra, khong_truy_cap = (
            lay_cancu_bao_cao(
                conn,
                hs,
                ma_don_vi
            )
        )


    # TẠO FILE WORD

    buffer = tao_bao_cao(

        hs,

        g.user["TenDonVi"],

        can_cu,

        can_kiem_tra,

        khong_truy_cap,

        g.user["HoTen"]

    )


    # GỬI FILE WORD VỀ TRÌNH DUYỆT

    response = send_file(

        buffer,

        as_attachment=True,

        download_name=f"Bao_cao_HS{id_hs:04d}.docx",

        mimetype=(
            "application/vnd.openxmlformats-"
            "officedocument.wordprocessingml.document"
        )

    )


    response.headers["Cache-Control"] = "no-store"

    response.headers["X-Content-Type-Options"] = "nosniff"


    return response
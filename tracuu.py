
from contextlib import closing
from functools import lru_cache
from pathlib import Path

import re
import unicodedata

from flask import (
    Blueprint, render_template, request,
    redirect, url_for, g, make_response
)

from database import ket_noi
from vanban import pham_vi_truy_cap


tracuu_bp = Blueprint("tracuu", __name__)


# ==========================================
# CẤU HÌNH TRA CỨU AI
# ==========================================

MODEL_PATH = (
    Path(__file__).resolve().parent
    / "models"
    / "multilingual-e5-small"
)

MAX_QUERY = 1200
MAX_CHUNKS = 2000
TOP_K = 6

# Ngưỡng thử nghiệm, không phải xác suất đúng

MIN_COSINE = 0.82
MIN_COVERAGE = 0.40


# ==========================================
# DANH SÁCH TỪ QUÁ CHUNG
# ==========================================

TU_CHUNG = set("""

    và hoặc là của có được phải không một các những này đó
    như theo tại về với trong cho từ đến khi nếu thì đối với
    người cá nhân cán bộ đảng viên tổ chức đơn vị quy định
    văn bản quyết định điều khoản điểm nội dung hành vi
    vi phạm thực hiện trường hợp làm việc đi xử lý

""".split())


# ==========================================
# NHÓM CỤM TỪ TƯƠNG ĐƯƠNG KHI TÌM KIẾM
# ==========================================

NHOM_CUM_TU = (

    (
        "đi làm việc trễ",
        "đi làm trễ",
        "đi làm muộn",
        "đi muộn",
        "đi trễ",
        "đến muộn",
        "đến trễ",
        "đến cơ quan muộn",
        "chậm giờ làm việc",
        "đi làm không đúng giờ",
        "không chấp hành giờ làm việc"
    ),

)


# ==========================================
# 1. KHỞI TẠO MÔ HÌNH AI
# ==========================================

@lru_cache(maxsize=1)
def tai_mo_hinh():

    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(
        str(MODEL_PATH),
        device="cpu",
        local_files_only=True,
        trust_remote_code=False
    )


# ==========================================
# 2. XỬ LÝ VÀ CHUẨN HÓA VĂN BẢN
# ==========================================

def bo_nhan_trang(text):

    text = re.sub(
        r"\[Trang\s+\d+\]",
        " ",
        text or ""
    )

    return text.replace(
        "[Không trích xuất được chữ]",
        " "
    )


def co_noi_dung(text):

    return any(
        c.isalpha()
        for c in bo_nhan_trang(text)
    )


# CHIA NHỎ VĂN BẢN

def chia_doan(
    noi_dung,
    kich_thuoc=650,
    chong_lap=100
):

    noi_dung = (noi_dung or "").strip()

    buoc = kich_thuoc - chong_lap

    for i in range(0, len(noi_dung), buoc):

        doan = noi_dung[
            i:i + kich_thuoc
        ].strip()

        if doan:
            yield doan

        if i + kich_thuoc >= len(noi_dung):
            break


# TÁCH TỪ

def tach_tu(text):

    text = unicodedata.normalize(
        "NFC",
        bo_nhan_trang(text)
    )

    text = text.casefold()

    return re.findall(
        r"[^\W\d_]+",
        text
    )


# LOẠI BỎ TỪ QUÁ CHUNG

def tu_dac_trung(words):

    return {
        w for w in words
        if w not in TU_CHUNG
    }


# KIỂM TRA CỤM TỪ

def co_cum(cum, van_ban):

    return (
        " " + cum + " "
    ) in (
        " " + van_ban + " "
    )


# ==========================================
# 3. TẠO CỤM TỪ TÌM KIẾM
# ==========================================

def tao_cum_tim_kiem(words):

    text = " ".join(words)

    cum = set()

    # Tạo cụm gồm 2, 3 hoặc 4 từ liền nhau

    for n in (2, 3, 4):

        for i in range(
            len(words) - n + 1
        ):

            phan = words[i:i + n]

            if len(
                tu_dac_trung(phan)
            ) >= 2:

                cum.add(
                    " ".join(phan)
                )


    # MỞ RỘNG CỤM TỪ TƯƠNG ĐƯƠNG

    mo_rong = set()

    for nhom in NHOM_CUM_TU:

        if any(
            co_cum(
                " ".join(tach_tu(x)),
                text
            )
            for x in nhom
        ):

            mo_rong.update(
                " ".join(tach_tu(x))
                for x in nhom
            )

    return cum, mo_rong


# ==========================================
# 4. TÍNH ĐIỂM TỪ KHÓA
# ==========================================

def diem_tu_khoa(
    words,
    cum,
    mo_rong,
    trich_doan
):

    words_vb = tach_tu(trich_doan)

    text_vb = " ".join(words_vb)

    q = tu_dac_trung(words)

    v = tu_dac_trung(words_vb)

    trung = q & v

    coverage = (
        len(trung)
        / max(len(q), 1)
    )


    # KIỂM TRA CỤM TỪ GỐC

    khop_cum = any(
        co_cum(x, text_vb)
        for x in cum
    )


    # KIỂM TRA CỤM TỪ MỞ RỘNG

    khop_mo_rong = any(
        co_cum(x, text_vb)
        for x in mo_rong
    )


    # Có cụm từ tương đương trong nguồn

    if khop_mo_rong:

        return 1.0


    # Loại bỏ nếu không đủ bằng chứng từ khóa

    if (
        not khop_cum

        or len(trung) < 2

        or coverage < MIN_COVERAGE
    ):

        return None

    return coverage


# ==========================================
# 5. LẤY DỮ LIỆU THEO QUYỀN ĐƠN VỊ
# ==========================================

def lay_ngu_lieu(ma_don_vi):

    pham_vi = """

        v.TrangThai = ?

        AND (
            (
                v.LoaiKho = 'chung'
                AND v.MaDonVi IS NULL
            )
            OR
            (
                v.LoaiKho = 'noibo'
                AND v.MaDonVi = ?
            )
        )

    """

    tham_so = (
        "Đã đối chiếu nguồn",
        ma_don_vi
    )


    with closing(ket_noi()) as conn:


        # LẤY NỘI DUNG VĂN BẢN

        van_ban = conn.execute("""

            SELECT
                v.MaVanBan,
                v.SoHieu,
                v.TenVanBan,
                v.LoaiKho,
                v.Nguon,
                v.NgayHieuLuc,
                v.NgayHetHieuLuc,
                v.TrangThai,
                v.NoiDung,

                NULL AS MaDieuKhoan,
                NULL AS Dieu,
                NULL AS Khoan,
                NULL AS Diem

            FROM VANBAN v

            WHERE

        """ + pham_vi, tham_so).fetchall()


        # LẤY DANH SÁCH ĐIỀU KHOẢN

        dieu_khoan = conn.execute("""

            SELECT
                v.MaVanBan,
                v.SoHieu,
                v.TenVanBan,
                v.LoaiKho,
                v.Nguon,
                v.NgayHieuLuc,
                v.NgayHetHieuLuc,
                v.TrangThai,

                d.NoiDung,
                d.MaDieuKhoan,
                d.Dieu,
                d.Khoan,
                d.Diem

            FROM DIEUKHOAN d

            JOIN VANBAN v
                ON v.MaVanBan = d.MaVanBan

            WHERE

        """ + pham_vi, tham_so).fetchall()


    # TẠO DANH SÁCH ỨNG VIÊN

    ung_vien = []

    for row in [*van_ban, *dieu_khoan]:

        meta = dict(row)

        noi_dung = meta.pop("NoiDung") or ""


        # Loại bỏ văn bản không có chữ

        if not co_noi_dung(noi_dung):

            continue


        for doan in chia_doan(noi_dung):

            # Loại bỏ đoạn chỉ có số trang

            if not co_noi_dung(doan):

                continue


            if len(ung_vien) >= MAX_CHUNKS:

                raise ValueError(
                    "Kho văn bản vượt giới hạn "
                    "tra cứu thử nghiệm. "
                    "Cần nâng cấp bộ chỉ mục."
                )


            # Giữ nguyên đoạn gốc
            # để chức năng lưu căn cứ đối chiếu

            ung_vien.append({

                **meta,

                "TrichDoan": doan

            })

    return ung_vien


# ==========================================
# 6. HYBRID SEARCH
# ==========================================

def tim_kiem_ai(noi_dung, ung_vien):

    if (
        not ung_vien
        or not noi_dung.strip()
    ):

        return []


    # CHIA NỘI DUNG TRUY VẤN

    cac_truy_van = list(
        chia_doan(noi_dung)
    )


    # --------------------------------------
    # GIAI ĐOẠN 1: LỌC TỪ KHÓA
    # --------------------------------------

    cap_khop = []

    for q, doan_q in enumerate(cac_truy_van):

        words = tach_tu(doan_q)

        cum, mo_rong = tao_cum_tim_kiem(
            words
        )

        for i, item in enumerate(ung_vien):

            diem_lex = diem_tu_khoa(
                words,
                cum,
                mo_rong,
                item["TrichDoan"]
            )

            if diem_lex is not None:

                cap_khop.append(
                    (q, i, diem_lex)
                )


    # Không có bằng chứng từ khóa
    # thì không trả về kết quả

    if not cap_khop:

        return []


    # DANH SÁCH ĐOẠN ĐẠT BỘ LỌC

    chi_so = sorted({
        i for _, i, _ in cap_khop
    })

    vi_tri = {
        i: pos
        for pos, i in enumerate(chi_so)
    }


    # --------------------------------------
    # GIAI ĐOẠN 2: TÌM KIẾM NGỮ NGHĨA
    # --------------------------------------

    mo_hinh = tai_mo_hinh()


    # CHUYỂN TRUY VẤN THÀNH VECTOR

    vec_q = mo_hinh.encode(

        [
            "query: " + q
            for q in cac_truy_van
        ],

        normalize_embeddings=True,

        show_progress_bar=False
    )


    # CHUYỂN ĐOẠN TRÍCH THÀNH VECTOR

    vec_vb = mo_hinh.encode(

        [
            "passage: "
            + bo_nhan_trang(
                ung_vien[i]["TrichDoan"]
            )

            for i in chi_so
        ],

        normalize_embeddings=True,

        batch_size=16,

        show_progress_bar=False
    )


    # TÍNH ĐỘ TƯƠNG ĐỒNG COSINE

    ma_tran = vec_vb @ vec_q.T

    tot_nhat = {}


    # --------------------------------------
    # GIAI ĐOẠN 3: KẾT HỢP HAI LOẠI ĐIỂM
    # --------------------------------------

    for q, i, diem_lex in cap_khop:

        diem_ai = float(
            ma_tran[vi_tri[i], q]
        )


        # LOẠI BỎ KẾT QUẢ DƯỚI NGƯỠNG

        if not (
            MIN_COSINE
            <= diem_ai
            <= 1.0001
        ):

            continue


        # TÍNH ĐIỂM HYBRID

        diem_hybrid = (

            0.70 * diem_ai

            + 0.30 * diem_lex

        )


        ket_qua = {

            **ung_vien[i],

            "DiemNguNghia": round(
                diem_ai, 4
            ),

            "DiemTuKhoa": round(
                diem_lex, 4
            ),

            "DiemKetHop": round(
                diem_hybrid, 4
            )

        }


        if (
            i not in tot_nhat

            or diem_hybrid
            > tot_nhat[i][0]
        ):

            tot_nhat[i] = (
                diem_hybrid,
                ket_qua
            )


    # --------------------------------------
    # GIAI ĐOẠN 4: SẮP XẾP KẾT QUẢ
    # --------------------------------------

    sap_xep = sorted(

        tot_nhat.values(),

        key=lambda x: (

            x[0],

            x[1]["MaDieuKhoan"] is not None

        ),

        reverse=True
    )


    # LOẠI BỎ TRÙNG LẶP

    ket_qua = []

    da_chon = set()

    for _, item in sap_xep:

        khoa = (

            item["MaVanBan"],

            item["MaDieuKhoan"]

        )

        if khoa in da_chon:

            continue

        da_chon.add(khoa)

        ket_qua.append(item)

        if len(ket_qua) >= TOP_K:

            break

    return ket_qua


# ==========================================
# 7. TRANG TRA CỨU AI
# ==========================================

@tracuu_bp.route(
    "/tracuu",
    methods=["GET", "POST"]
)
def tra_cuu():


    # KIỂM TRA ĐĂNG NHẬP

    if g.user is None:

        return redirect(
            url_for("dang_nhap")
        )


    # KIỂM TRA QUYỀN ĐƠN VỊ

    ma_don_vi, _ = pham_vi_truy_cap(
        "noibo"
    )


    # KHỞI TẠO

    ket_qua = []

    noi_dung = ""

    thong_bao = None


    # XỬ LÝ YÊU CẦU

    if request.method == "POST":

        noi_dung = request.form.get(
            "noi_dung", ""
        ).strip()


        # KIỂM TRA NỘI DUNG NHẬP

        if (
            not noi_dung
            or len(noi_dung) > MAX_QUERY
        ):

            thong_bao = (
                "Vui lòng nhập mô tả "
                "từ 1 đến 1.200 ký tự."
            )

            noi_dung = noi_dung[:MAX_QUERY]

        else:

            try:

                ung_vien = lay_ngu_lieu(
                    ma_don_vi
                )


                if not ung_vien:

                    thong_bao = (

                        "Chưa có nội dung văn bản "
                        "đã đối chiếu nguồn trong kho "
                        "được phép truy cập."

                    )

                else:

                    ket_qua = tim_kiem_ai(
                        noi_dung,
                        ung_vien
                    )


                    # KHÔNG TÌM THẤY NGUỒN

                    if not ket_qua:

                        thong_bao = (

                            "Chưa tìm thấy đoạn văn bản "
                            "đủ liên quan trong kho "
                            "được phép truy cập. "

                            "Hãy thử mô tả cụ thể hơn "
                            "hoặc bổ sung tài liệu."

                        )


            except ValueError as e:

                thong_bao = str(e)


            except Exception:

                thong_bao = (

                    "Không thể chạy tra cứu AI "
                    "cục bộ. Kiểm tra mô hình "
                    "và kho văn bản."

                )


    # TRẢ KẾT QUẢ VỀ HTML

    response = make_response(

        render_template(

            "tracuu.html",

            user=g.user,

            noi_dung=noi_dung,

            ket_qua=ket_qua,

            thong_bao=thong_bao

        )

    )

    response.headers[
        "Cache-Control"
    ] = "no-store"

    return response

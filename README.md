# Nền tảng Trí tuệ Tiếp thị NTX (Marketing Intelligence Platform)

Đồ án ngành Khoa học Máy tính — Trường Đại học Mở TP. Hồ Chí Minh.  
Hệ thống tích hợp phân tích hiệu suất chiến dịch quảng cáo, dự báo lượt chuyển đổi (`Conversions`) và `ROAS` bằng hồi quy Ridge có giải thích, mô phỏng kịch bản ngân sách (`What-If`) và phân hệ quản lý khách hàng CRM B2B theo phân quyền RBAC phẳng (4 vai trò / 27 mã quyền).

## Cấu trúc thư mục

- `backend/`: REST API (FastAPI — 105 điểm cuối, SQLAlchemy 2, Alembic 33 bảng, PostgreSQL 16 / SQLite demo) và mô-đun học máy (scikit-learn).
  - `backend/app/`: mã nguồn API, dịch vụ nghiệp vụ, mô hình dữ liệu và bảo mật JWT/RBAC.
  - `backend/alembic/`: chuỗi migration cơ sở dữ liệu `0001`–`0005`.
  - `backend/artifacts/ml/`: các mô hình Ridge `v2.0.0` đã huấn luyện và siêu dữ liệu đánh giá.
  - `backend/scripts/`: kịch bản khởi tạo CSDL demo (`prepare_demo_database.py`), nạp dữ liệu mẫu và sao lưu/khôi phục PostgreSQL.
- `frontend/`: Giao diện web React 18, TypeScript 5, Vite 5 (website công khai và khu vực nội bộ theo 4 vai trò).
- `data/raw/`: Tệp dữ liệu thực nghiệm `Coffeeshop_Personalization_Campaign_Data.csv` (1.872 dòng, 36 cấu hình × 52 tuần, chuẩn xuống dòng LF, SHA-256: `9b0bc4b5f074255c51fb71943662c0eca9d42580d3b42c66faaa9effd3b0031f`).
- `ml/`: Kịch bản huấn luyện (`train_production_models.py`), đối chiếu chỉ số (`validate_metrics.py`) và tái lập thực nghiệm mở rộng Bảng 4.5 / OLS / kiểm định thống kê (`run_extended_experiments.py`).
- `tests/`: Bộ kiểm thử đơn vị (`pytest`) và `tests/verification/` (kịch bản + 5 nhật ký kiểm thử `01`–`05` đối chiếu với **Bảng 4.9** báo cáo).

## Hướng dẫn cài đặt và chạy thử

### 1. Backend (FastAPI)

Yêu cầu: Python 3.11+, Node.js 20+.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r backend/requirements.txt
```

Sao chép `.env.example` thành `.env` và điền thông số kết nối PostgreSQL 16 (hoặc dùng SQLite cục bộ cùng lược đồ 33 bảng để chạy thử nhanh):

```powershell
# Chạy thử nhanh với SQLite cục bộ (tự khởi tạo dữ liệu mẫu 33 bảng)
$env:DATABASE_URL="sqlite:///./backend/local_demo.db"
$env:MIP_JWT_SECRET_KEY="local-demo-secret-key-at-least-32-chars"
$env:MIP_APP_ENV="development"
$env:MIP_REQUIRE_POSTGRESQL="0"
$env:MIP_CORS_ORIGINS="http://127.0.0.1:5173,http://localhost:5173"
python backend/scripts/prepare_demo_database.py --database backend/local_demo.db
python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8001
```

Kiểm tra nhanh tình trạng máy chủ: mở `http://127.0.0.1:8001/health` (trả HTTP `200`).

### 2. Frontend (React + Vite)

Mở một cửa sổ terminal khác:

```powershell
cd frontend
npm install
$env:VITE_API_BASE_URL="http://127.0.0.1:8001/api/v1"
npm run dev
```

Mở trình duyệt tại `http://localhost:5173` (hoặc `http://127.0.0.1:5173`).

### 3. Tài khoản trình diễn nội bộ (môi trường demo)

- Chuyên viên Phân tích (`MARKETING_ANALYST`): `analyst@mip.vn`
- Trưởng phòng Kinh doanh (`SALES_MANAGER`): `sales.manager@mip.vn`
- Nhân viên Kinh doanh (`SALES_STAFF`): `sales1@mip.vn`, `sales2@mip.vn`
- Quản trị viên (`ADMIN`): `admin@mip.vn`

*(Mật khẩu trình diễn mặc định trong môi trường `development`: `Mip@2026`, khai báo tại `backend/app/services/crm_service.py`.)*

### 4. Lưu ý phạm vi vận hành

- **Phân hệ Gợi ý & diễn giải (DSS):** Mặc định xử lý tất định nội bộ (không cần khóa API bên ngoài). Khi bật tùy chọn `GEMINI_API_KEY`, nội dung câu hỏi tự do (không kèm dữ liệu định danh PII CRM) được gửi tới Google Gemini để tổng hợp diễn đạt.
- **Phân hệ Quản trị (Users / Employees / Roles):** Trên giao diện hiện chạy chế độ mô phỏng ngoại tuyến an toàn (`35/35` kịch bản kiểm thử) nhằm tránh tự thu hồi quyền khi trình diễn; API quản trị và Nhật ký kiểm toán phía máy chủ đã sẵn sàng và kiểm chứng qua RBAC (chi tiết tại **Bảng B.4** báo cáo).

## Chạy kiểm thử

```powershell
# 1. Đối chiếu số liệu CSV gốc & tái lập thực nghiệm mở rộng (Bảng 4.5, Factorial/Retargeting OLS, Bootstrap/t-test)
python ml/validate_metrics.py
python ml/run_extended_experiments.py

# 2. Kiểm thử lõi ngoại tuyến Backend + Frontend (10/10) và hợp đồng CRM/RBAC (2/2)
python tests/verification/test_blite_offline.py
node tests/verification/verify_crm_crud_offline.mjs

# 3. Kiểm tra TypeScript & đóng gói Frontend
cd frontend && npm run build && cd ..
```

Để chạy lại 2 bộ kiểm thử API toàn trình (`40/40` + `14/14` = `54/54`) đối chiếu với **Bảng 4.9** báo cáo, xem hướng dẫn biến môi trường chi tiết tại [`tests/verification/README.md`](tests/verification/README.md).

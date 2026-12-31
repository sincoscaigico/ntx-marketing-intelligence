# Nền tảng Trí tuệ Tiếp thị NTX (Marketing Intelligence Platform)

Đồ án ngành Khoa học Máy tính — Trường Đại học Mở TP. Hồ Chí Minh.  
Hệ thống tích hợp phân tích hiệu suất chiến dịch quảng cáo, dự báo lượt chuyển đổi (Conversions) và ROAS bằng hồi quy Ridge có giải thích, mô phỏng kịch bản ngân sách (What-If) và phân hệ quản lý khách hàng CRM B2B theo phân quyền RBAC.

## Cấu trúc thư mục

- `backend/`: REST API (FastAPI, SQLAlchemy 2, Alembic 33 bảng, PostgreSQL 16 / SQLite demo) và mô-đun học máy (scikit-learn).
  - `backend/app/`: mã nguồn API, dịch vụ nghiệp vụ, mô hình dữ liệu và bảo mật JWT/RBAC.
  - `backend/alembic/`: chuỗi migration cơ sở dữ liệu `0001`–`0005`.
  - `backend/artifacts/ml/`: các mô hình Ridge `v2.0.0` đã huấn luyện và siêu dữ liệu đánh giá.
- `frontend/`: Giao diện web React 18, TypeScript 5, Vite 5 (website công khai và khu vực nội bộ theo 4 vai trò).
- `data/raw/`: Tệp dữ liệu thực nghiệm `Coffeeshop_Personalization_Campaign_Data.csv` (1.872 dòng, 36 cấu hình × 52 tuần).
- `ml/`: Kịch bản huấn luyện (`train_production_models.py`) và đối chiếu chỉ số (`validate_metrics.py`).
- `tests/`: Bộ kiểm thử đơn vị và `tests/verification/` (kịch bản + nhật ký kiểm thử đối chiếu với Bảng 4.9 báo cáo).

## Hướng dẫn cài đặt và chạy thử

### 1. Backend (FastAPI)

```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
pip install -r backend/requirements.txt
```

Sao chép `.env.example` thành `.env` và điền thông số kết nối PostgreSQL 16 (hoặc dùng SQLite cục bộ để chạy thử nhanh):

```powershell
# Chạy thử nhanh với SQLite cục bộ (tự khởi tạo dữ liệu mẫu 33 bảng)
$env:DATABASE_URL="sqlite:///./backend/local_demo.db"
$env:MIP_JWT_SECRET_KEY="local-demo-secret-key-at-least-32-chars"
$env:MIP_APP_ENV="development"
$env:MIP_REQUIRE_POSTGRESQL="0"
python backend/scripts/prepare_demo_database.py --database backend/local_demo.db
python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8001
```

### 2. Frontend (React + Vite)

```powershell
cd frontend
npm install
$env:VITE_API_BASE_URL="http://127.0.0.1:8001/api/v1"
npm run dev
```

Mở trình duyệt tại `http://localhost:5173`.

### 3. Tài khoản trình diễn nội bộ (môi trường demo)

- Chuyên viên Phân tích (`MARKETING_ANALYST`): `analyst@mip.vn`
- Trưởng phòng Kinh doanh (`SALES_MANAGER`): `sales.manager@mip.vn`
- Nhân viên Kinh doanh (`SALES_STAFF`): `sales1@mip.vn`, `sales2@mip.vn`
- Quản trị viên (`ADMIN`): `admin@mip.vn`

*(Mật khẩu trình diễn mặc định trong môi trường `development`: `Mip@2026`, khai báo tại `backend/app/services/crm_service.py`.)*

## Chạy kiểm thử

Chi tiết các lệnh kiểm thử tự động và tệp nhật ký đối chiếu xem tại [`tests/verification/README.md`](tests/verification/README.md):

```bash
python tests/verification/test_blite_offline.py
node tests/verification/verify_crm_crud_offline.mjs
python tests/verification/verify_e2e_api_wo6.py
python tests/verification/verify_e2e_new_features.py
```

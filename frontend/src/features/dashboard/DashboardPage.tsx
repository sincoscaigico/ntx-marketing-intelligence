import React, { useMemo } from "react";
import { AccessDeniedState, InlineFeedback } from "../../components/internal";
import { Badge, PageHeader } from "../../components/ui/Primitives";
import { useAuth } from "../../context/AuthContext";
import type { UserRole } from "../../types/auth";
import { getDashboardWidgetPlan } from "./dashboardPlan";
import {
  AdminDashboardView,
  MarketingAnalystDashboardView,
  SalesManagerDashboardView,
  SalesStaffDashboardView,
} from "./views/RoleDashboardViews";

const ROLE_WORKSPACE_DESCRIPTIONS: Readonly<Record<UserRole, string>> = {
  ADMIN:
    "Không gian giám sát quản trị hệ thống, trạng thái tài khoản nhân sự, nhật ký hoạt động và dữ liệu phân tích.",
  SALES_MANAGER:
    "Không gian điều hành đội ngũ kinh doanh, theo dõi phễu chuyển đổi 8 giai đoạn, hàng đợi phân công và hiệu suất tiếp thị.",
  SALES_STAFF:
    "Không gian làm việc kinh doanh cá nhân hiển thị khách hàng tiềm năng, lịch chăm sóc và lịch hẹn thuộc phạm vi phụ trách của bạn.",
  MARKETING_ANALYST:
    "Không gian phân tích chiến dịch, phễu chuyển đổi ẩn danh, dữ liệu CSV và dự báo hiệu quả tiếp thị.",
};

const ROLE_DISPLAY_VI: Readonly<Record<UserRole, string>> = {
  ADMIN: "Quản trị viên hệ thống",
  SALES_MANAGER: "Trưởng phòng Kinh doanh",
  SALES_STAFF: "Nhân viên Kinh doanh",
  MARKETING_ANALYST: "Chuyên viên Phân tích",
};

export const DashboardPage: React.FC = () => {
  const { user } = useAuth();

  const plan = useMemo(() => getDashboardWidgetPlan(user), [user]);
  const widgetSet = useMemo(() => new Set(plan.widgets), [plan.widgets]);

  if (!user || !plan.roleCode) {
    return (
      <AccessDeniedState
        title="Không thể hiển thị bảng điều khiển nội bộ"
        description="Tài khoản chưa có quyền hợp lệ từ máy chủ để hiển thị các thành phần bảng điều khiển."
        moduleLabel="Bảng điều khiển"
        roleCode={user?.role_code ?? null}
        backHref="/internal/login"
        backLabel="Về trang đăng nhập"
      />
    );
  }

  return (
    <div className="stack-lg">
      <PageHeader
        title={`Xin chào, ${user.full_name}`}
        subtitle={ROLE_WORKSPACE_DESCRIPTIONS[plan.roleCode]}
        badge={
          <div style={{ display: "flex", alignItems: "center", gap: "var(--space-2)", flexWrap: "wrap" }}>
            <Badge variant="primary">{ROLE_DISPLAY_VI[plan.roleCode]}</Badge>
            {user.employee_code && (
              <Badge variant="info">
                <span className="mono">{user.employee_code}</span>
              </Badge>
            )}
          </div>
        }
      />

      {plan.widgets.length === 0 ? (
        <InlineFeedback
          variant="warning"
          title="Chưa có widget nào được cấp quyền hiển thị"
          message="Tài khoản hiện không sở hữu mã quyền đọc nào tương ứng với các widget của Dashboard. Vui lòng liên hệ quản trị viên nếu bạn cần bổ sung quyền."
        />
      ) : (
        <>
          {plan.roleCode === "ADMIN" && <AdminDashboardView widgets={widgetSet} />}
          {plan.roleCode === "SALES_MANAGER" && <SalesManagerDashboardView widgets={widgetSet} />}
          {plan.roleCode === "SALES_STAFF" && <SalesStaffDashboardView widgets={widgetSet} />}
          {plan.roleCode === "MARKETING_ANALYST" && (
            <MarketingAnalystDashboardView widgets={widgetSet} />
          )}
        </>
      )}
    </div>
  );
};

export default DashboardPage;

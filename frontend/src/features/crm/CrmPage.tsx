import React, { useMemo } from "react";
import { Link } from "react-router-dom";
import { AccessDeniedState } from "../../components/internal";
import { Badge, PageHeader } from "../../components/ui/Primitives";
import { useAuth } from "../../context/AuthContext";
import { getCrmWorkflowCapabilities } from "./crmAccess";

export const CrmPage: React.FC = () => {
  const { user } = useAuth();
  const caps = useMemo(() => getCrmWorkflowCapabilities(user), [user]);

  if (!user || !caps.canEnterCrm) {
    return (
      <AccessDeniedState
        moduleLabel="Khách hàng (CRM)"
        roleCode={user?.role_code ?? null}
        backHref="/internal/dashboard"
      />
    );
  }

  const entries = [
    caps.canListLeads && {
      to: "/internal/crm/leads",
      title: "Khách hàng tiềm năng",
      meta: "Pipeline 8 giai đoạn",
      desc: "Quản lý cơ hội kinh doanh, phân công phụ trách, cập nhật tiến độ và nhu cầu dịch vụ.",
    },
    caps.canListAccounts && {
      to: "/internal/crm/accounts",
      title: "Doanh nghiệp",
      meta: "Hồ sơ tổ chức",
      desc: "Danh bạ khách hàng doanh nghiệp & đối tác, tự động che thông tin nhạy cảm theo phân quyền.",
    },
    caps.canViewAccountContacts && {
      to: "/internal/crm/contacts",
      title: "Người liên hệ",
      meta: "Đầu mối làm việc",
      desc: "Tra cứu chức danh, email và số điện thoại gắn trực tiếp với từng doanh nghiệp.",
    },
    caps.canReadFollowUps && {
      to: "/internal/crm/follow-ups",
      title: "Lịch chăm sóc",
      meta: "Nhắc việc",
      desc: "Theo dõi tác vụ chăm sóc, lọc việc quá hạn, dời lịch hoặc xác nhận hoàn tất.",
    },
    caps.canReadAppointments && {
      to: "/internal/crm/appointments",
      title: "Lịch hẹn",
      meta: "Lịch tư vấn",
      desc: "Quản lý lịch họp trực tuyến, gặp trực tiếp hoặc trao đổi điện thoại với khách hàng.",
    },
    caps.canReadConsultations && {
      to: "/internal/crm/consultations",
      title: "Yêu cầu tư vấn",
      meta: "Từ Website",
      desc: "Danh sách yêu cầu tư vấn dịch vụ gửi từ trang công khai, liên kết thẳng với hồ sơ CRM.",
    },
    caps.canReadContactInquiries && {
      to: "/internal/crm/inquiries",
      title: "Liên hệ chung",
      meta: caps.canTriageContactInquiries ? "Phân loại & Xử lý" : "Theo dõi",
      desc: "Hộp thư tiếp nhận tin nhắn hợp tác và câu hỏi chung từ trang Liên hệ.",
    },
  ].filter(Boolean) as readonly {
    readonly to: string;
    readonly title: string;
    readonly meta: string;
    readonly desc: string;
  }[];

  return (
    <div className="stack-md">
      <PageHeader
        title="Quản lý Khách hàng (CRM)"
        subtitle="Chọn phân mục nghiệp vụ bên dưới hoặc dùng thanh điều hướng phía trên để làm việc trực tiếp."
        badge={
          caps.isReadOnlyOversight ? <Badge variant="info">Chế độ giám sát</Badge> : undefined
        }
      />

      <div className="mip-dash-grid-2">
        {entries.map((entry) => (
          <Link
            key={entry.to}
            to={entry.to}
            className="mip-crm-entry-card"
            style={{ textDecoration: "none", color: "inherit" }}
          >
            <div className="mip-crm-entry-header">
              <h2 className="mip-crm-entry-title">{entry.title}</h2>
              <span style={{ fontSize: "12px", color: "var(--mip-int-text-muted)", fontWeight: 500 }}>
                {entry.meta}
              </span>
            </div>
            <p className="mip-crm-entry-desc">{entry.desc}</p>
            <span style={{ fontSize: "0.82rem", fontWeight: 600, color: "var(--mip-int-accent)" }}>
              Mở danh sách →
            </span>
          </Link>
        ))}
      </div>
    </div>
  );
};

export default CrmPage;

/**
 * Local editorial knowledge source for the Public Insights page (/insights)
 * Strict honesty policy:
 * - Clearly authored educational content grounded in defensible marketing & analytics principles.
 * - Zero fabricated client case studies, testimonials, expert quotes, author personas,
 *   publication dates, revenue lifts, or ROAS claims.
 * - Zero invented blog CMS API endpoints.
 */

export type InsightTopic =
  | "Phân tích quảng cáo"
  | "Đo lường & KPI"
  | "Phễu & Đối tượng"
  | "Quyết định & Machine Learning"
  | "Chiến lược số";

export interface EditorialArticle {
  readonly id: string;
  readonly topic: InsightTopic;
  readonly title: string;
  readonly summary: string;
  readonly keyTakeaways: readonly string[];
  readonly body: readonly string[];
  readonly relatedServiceCode: string;
  readonly relatedServiceLabel: string;
}

export interface TransparencyPrinciple {
  readonly title: string;
  readonly detail: string;
}

export const INSIGHT_TOPICS: readonly InsightTopic[] = [
  "Phân tích quảng cáo",
  "Đo lường & KPI",
  "Phễu & Đối tượng",
  "Quyết định & Machine Learning",
  "Chiến lược số",
];

export const FEATURED_INSIGHT: EditorialArticle = {
  id: "roas-and-its-limitations",
  topic: "Đo lường & KPI",
  title: "Ảo giác ROAS tổng hợp: Vì sao tối ưu theo một con số dễ dẫn đến cắt nhầm nguồn tăng trưởng",
  summary:
    "ROAS cao trên báo cáo không đồng nghĩa với chiến lược ngân sách lành mạnh. Nếu đọc tách rời khỏi tầng phễu, biên lợi nhuận và quy mô chi tiêu, doanh nghiệp dễ dồn tiền vào nhóm bám đuổi và làm cạn nguồn khách hàng mới.",
  keyTakeaways: [
    "ROAS chỉ phản ánh tỷ lệ doanh thu ghi nhận trên chi phí quảng cáo, chưa phản ánh biên lợi nhuận gộp hay chi phí vận hành.",
    "Một chiến dịch có ROAS cao hơn ở nhóm retargeting không đồng nghĩa với việc nên cắt toàn bộ ngân sách tìm kiếm khách hàng mới.",
    "Cần đọc ROAS cùng CTR, số lượng chuyển đổi thực tế, CPA và khoảng chi tiêu lịch sử trước khi điều chỉnh ngân sách.",
  ],
  body: [
    "Trong nhiều báo cáo tiếp thị, ROAS thường được dùng như tiêu chí duy nhất để quyết định tăng hay giảm ngân sách. Tuy nhiên, bản chất của ROAS là một tỷ số tổng hợp nhạy cảm với giai đoạn phễu chuyển đổi và cách phân bổ ghi nhận chuyển đổi của từng nền tảng.",
    "Khi doanh nghiệp so sánh trực tiếp một nhóm quảng cáo tiếp cận khách hàng mới với một nhóm bám đuổi (retargeting), nhóm bám đuổi thường có ROAS bề mặt tốt hơn vì người xem đã nhận diện thương hiệu trước đó. Nếu dồn toàn bộ ngân sách về nhóm này, nguồn khách hàng đi vào đầu phễu sẽ thu hẹp dần và hiệu quả chung giảm theo sau.",
    "Cách đọc đáng tin cậy hơn là đặt ROAS song song với bối cảnh phễu, mức chi tiêu tuần, mật độ chuyển đổi và ranh giới dữ liệu lịch sử. Trong các kỳ không phát sinh chuyển đổi, CPA không xác định và không nên quy đổi tùy tiện thành 0 để tránh làm méo trung bình báo cáo.",
  ],
  relatedServiceCode: "MARKETING_ANALYTICS",
  relatedServiceLabel: "Marketing Analytics (Phân tích dữ liệu Marketing)",
};

export const EDITORIAL_ARTICLES: readonly EditorialArticle[] = [
  {
    id: "consistent-campaign-comparisons",
    topic: "Phân tích quảng cáo",
    title: "Chuẩn hóa thước đo trước khi so sánh: Nền tảng để không phân bổ sai ngân sách",
    summary:
      "So sánh các chiến dịch chạy trên định nghĩa chuyển đổi hoặc đơn vị tổng hợp khác nhau luôn tạo ra kết luận lệch chuẩn. Ba nguyên tắc cố định quy ước đo lường trước khi đánh giá hiệu suất.",
    keyTakeaways: [
      "Thống nhất khung thời gian quan sát và công thức tính chỉ số trước khi đối chiếu.",
      "Phân biệt rõ dữ liệu lặp theo cấu hình chiến dịch qua nhiều tuần với các chiến dịch độc lập.",
      "Tách bạch chỉ số quan sát trực tiếp và chỉ số suy ra trong mọi báo cáo quản trị.",
    ],
    body: [
      "Khi đánh giá nhiều chiến dịch chạy song song, sai sót phổ biến nhất không nằm ở công cụ trực quan hóa mà ở việc gộp chung dữ liệu không đồng nhất đơn vị đo. Ví dụ, trung bình cộng tỷ lệ CTR theo từng tuần có ý nghĩa khác với tỷ lệ gộp trên tổng lượt hiển thị.",
      "Để so sánh có giá trị hành động, đội ngũ cần cố định quy ước đo lường theo từng nhóm cấu hình (phễu, đối tượng, mức độ sáng tạo và cơ chế bám đuổi), đồng thời ghi rõ giả định khi tính các chỉ số suy ra như doanh thu ước tính hay CPA tổng hợp.",
    ],
    relatedServiceCode: "PAID_ADS",
    relatedServiceLabel: "Quảng cáo trả phí (Paid Ads)",
  },
  {
    id: "reading-marketing-funnel-performance",
    topic: "Phễu & Đối tượng",
    title: "Định vị đúng nút thắt theo từng tầng phễu thay vì chỉ nhìn điểm chuyển đổi cuối",
    summary:
      "Khi lượng cơ hội kinh doanh giảm, thay đổi kênh quảng cáo ngay lập tức thường không giải quyết gốc rễ. Cách tách tín hiệu đầu, giữa và cuối phễu để dồn nguồn lực đúng điểm nghẽn.",
    keyTakeaways: [
      "Tỷ lệ nhấp thấp nhưng trang đích chuyển đổi tốt thường gợi ý bài toán ở thông điệp sáng tạo hoặc tệp đối tượng.",
      "Lưu lượng truy cập cao nhưng ít yêu cầu tư vấn cần rà soát lại tốc độ, bố cục và sự rõ ràng của trang đích.",
      "Phân tách hành vi từng tầng giúp tránh thay đổi nhầm mắt xích đang hoạt động ổn định.",
    ],
    body: [
      "Một chiến dịch tiếp thị số là chuỗi nhiều bước liên kết từ nhận biết, tương tác đến gửi yêu cầu tư vấn. Khi số lượng khách hàng tiềm năng sụt giảm, phản xạ thông thường là thay đổi ngay nền tảng quảng cáo mà chưa kiểm tra xem sự sụt giảm xảy ra ở điểm nào trên phễu.",
      "Việc tách rời chỉ số đầu phễu (khả năng thu hút chú ý), giữa phễu (mức độ liên quan của thông điệp) và cuối phễu (trải nghiệm trang đích và quy trình gửi nhu cầu) giúp đội ngũ tập trung nguồn lực vào đúng nút thắt tạo ra khác biệt lớn nhất.",
    ],
    relatedServiceCode: "WEB_DESIGN",
    relatedServiceLabel: "Thiết kế Website chuẩn chuyển đổi",
  },
  {
    id: "correlation-vs-causation",
    topic: "Đo lường & KPI",
    title: "Tương quan không phải nhân quả: Bẫy diễn giải phổ biến khi tăng ngân sách quảng cáo",
    summary:
      "Hai chỉ số cùng tăng trong dữ liệu lịch sử không tự chứng minh việc rót thêm tiền sẽ giữ nguyên tỷ suất hoàn vốn. Tư duy kiểm chứng cần thiết trước khi mở rộng quy mô chiến dịch.",
    keyTakeaways: [
      "Chênh lệch hiệu suất giữa hai nhóm trong dữ liệu lịch sử là mức tăng quan sát (observed lift), không mặc nhiên là bằng chứng nhân quả.",
      "Yếu tố mùa vụ, khuyến mãi hoặc thay đổi chất lượng nội dung có thể đồng thời tác động tới cả chi tiêu và chuyển đổi.",
      "Cần kết hợp kiểm thử có đối chiếu thay vì khẳng định tăng ngân sách chắc chắn sẽ nâng ROAS.",
    ],
    body: [
      "Trong phân tích tiếp thị thực nghiệm, rất dễ rơi vào ngộ nhận rằng cứ thấy một nhóm cấu hình có hiệu suất trung bình cao hơn là có thể mở rộng vô hạn với cùng tỷ lệ sinh lời. Thực tế, dữ liệu quan sát thường chịu ảnh hưởng của nhiều biến đồng thời như độ bão hòa tệp khách hàng hoặc thời điểm trong năm.",
      "Vì vậy, báo cáo phân tích chuyên nghiệp luôn diễn giải chênh lệch theo ngôn ngữ cẩn trọng: chỉ ra mối liên hệ quan sát được, nêu rõ yếu tố gây nhiễu tiềm ẩn và đề xuất bước thử nghiệm có kiểm soát trước khi thay đổi ngân sách ở quy mô lớn.",
    ],
    relatedServiceCode: "MARKETING_ANALYTICS",
    relatedServiceLabel: "Marketing Analytics (Phân tích dữ liệu Marketing)",
  },
  {
    id: "uncertainty-in-marketing-predictions",
    topic: "Quyết định & Machine Learning",
    title: "Quản trị độ bất định: Vì sao dự báo ngân sách cần đi kèm cảnh báo ngoại suy",
    summary:
      "Một con số dự phóng đơn lẻ thiếu ranh giới dữ liệu lịch sử dễ tạo cảm giác chắc chắn giả tạo. Cách đánh giá độ tin cậy của mô hình định lượng trước khi đưa vào quyết định phân bổ.",
    keyTakeaways: [
      "Mô hình học máy học từ phân phối dữ liệu lịch sử; khi ngân sách thử nghiệm vượt ra ngoài vùng quan sát, sai số có thể tăng nhanh.",
      "Cần đánh giá mô hình bằng tập kiểm tra tôn trọng trình tự thời gian để tránh rò rỉ dữ liệu.",
      "Kết quả mô phỏng What-If là tài liệu tham chiếu hỗ trợ quyết định, không phải cam kết thương mại.",
    ],
    body: [
      "Ứng dụng Machine Learning vào tiếp thị không nhằm thay thế phán đoán thị trường của nhà quản lý bằng một con số tuyệt đối. Giá trị thực chất của mô hình nằm ở khả năng kiểm tra nhanh nhiều kịch bản kết hợp giữa cấu hình chiến dịch và mức chi tiêu trong vùng dữ liệu đã quan sát.",
      "Khi một kịch bản đi ra ngoài dải chi tiêu lịch sử hoặc thuộc nhóm dịch vụ chưa có dữ liệu huấn luyện tương ứng, hệ thống hỗ trợ quyết định phải cảnh báo rõ ràng giới hạn ngoại suy để doanh nghiệp không đặt kỳ vọng vượt ngoài cơ sở dữ liệu.",
    ],
    relatedServiceCode: "PAID_ADS",
    relatedServiceLabel: "Quảng cáo trả phí (Paid Ads)",
  },
  {
    id: "audience-and-retargeting-data",
    topic: "Phễu & Đối tượng",
    title: "Chống bão hòa retargeting: Tổ chức tệp đối tượng và tần suất theo hành trình mua",
    summary:
      "Lặp lại một thông điệp cho mọi lượt truy cập nhanh chóng làm giảm hiệu suất chi tiêu. Khung phân tầng kịch bản bám đuổi theo mức độ quan tâm thực tế của khách hàng doanh nghiệp.",
    keyTakeaways: [
      "Tách biệt thông điệp dành cho nhóm lần đầu tiếp cận và nhóm đã tương tác sâu với nội dung dịch vụ.",
      "Đồng bộ dữ liệu tương tác giữa quảng cáo, nội dung mạng xã hội và kịch bản email tự động.",
      "Kiểm soát tần suất tiếp cận để giữ trải nghiệm thương hiệu tích cực và tránh suy giảm hiệu suất.",
    ],
    body: [
      "Retargeting thường mang lại tín hiệu chuyển đổi tốt hơn nhóm lạnh vì người dùng đã có mức độ quan tâm ban đầu. Tuy nhiên, nếu toàn bộ nhóm người truy cập đều nhận chung một thông điệp lặp đi lặp lại, hiệu quả sẽ nhanh chóng bão hòa.",
      "Doanh nghiệp nên phân tầng thông điệp theo hành vi cụ thể — từ tìm hiểu chung, xem chi tiết nhóm dịch vụ đến chuẩn bị trao đổi tư vấn — đồng thời kết hợp kênh nội dung và tự động hóa chăm sóc để duy trì mạch giao tiếp nhất quán.",
    ],
    relatedServiceCode: "EMAIL_AUTOMATION",
    relatedServiceLabel: "Email Marketing & Automation",
  },
  {
    id: "integrated-digital-strategy-and-local-presence",
    topic: "Chiến lược số",
    title: "Khép kín mạch dữ liệu từ kênh tiếp cận công khai đến quản trị cơ hội CRM",
    summary:
      "Đầu tư đa kênh sẽ thất thoát giá trị nếu tín hiệu nhu cầu bị đứt gãy giữa tiếp thị và kinh doanh. Cách tổ chức điểm tiếp nhận công khai liên thông chặt với quy trình CRM nội bộ.",
    keyTakeaways: [
      "Xác định rõ vai trò bổ trợ giữa kênh kéo nhu cầu ngắn hạn và kênh xây dựng niềm tin dài hạn.",
      "Gắn nguồn tiếp nhận website với quy trình chăm sóc CRM nội bộ để đánh giá chất lượng cơ hội kinh doanh.",
      "Tách biệt rõ liên hệ thông thường và yêu cầu tư vấn dịch vụ để đội ngũ phản hồi đúng trọng tâm.",
    ],
    body: [
      "Trong môi trường tiếp thị B2B và bán lẻ đa điểm chạm, khách hàng hiếm khi ra quyết định ngay lần tương tác đầu tiên. Họ có thể tìm thấy doanh nghiệp qua tìm kiếm địa phương, đọc nội dung chuyên môn trên mạng xã hội, rồi quay lại website tìm hiểu danh mục dịch vụ trước khi gửi yêu cầu tư vấn.",
      "Khi hạ tầng website, danh mục dịch vụ và quy trình tiếp nhận CRM được thiết kế đồng bộ, đội ngũ kinh doanh nhận được ngữ cảnh nhu cầu đầy đủ hơn, còn đội ngũ tiếp thị có cơ sở thực tế để đánh giá đóng góp của từng kênh.",
    ],
    relatedServiceCode: "DIGITAL_MARKETING",
    relatedServiceLabel: "Chiến lược Digital Marketing tổng thể",
  },
];

export const DATA_TRANSPARENCY_PRINCIPLES: readonly TransparencyPrinciple[] = [
  {
    title: "Giới hạn phạm vi dữ liệu",
    detail:
      "Mỗi bộ dữ liệu chỉ phản ánh đúng bối cảnh, khung thời gian và tập cấu hình đã quan sát; không suy rộng tùy tiện sang ngành hàng hay dịch vụ chưa có dữ liệu tương ứng.",
  },
  {
    title: "Khác biệt chuẩn đo lường",
    detail:
      "Các nền tảng quảng cáo và công cụ phân tích có cơ chế ghi nhận chuyển đổi khác nhau; báo cáo luôn cần làm rõ định nghĩa chỉ số và nguồn số liệu.",
  },
  {
    title: "Độ bất định trong dự báo",
    detail:
      "Dự báo thống kê và Machine Learning luôn đi kèm sai số tiềm ẩn do biến động thị trường, đối thủ và chất lượng thực thi thực tế.",
  },
  {
    title: "Rủi ro ngoại suy ngoài vùng lịch sử",
    detail:
      "Mọi mô phỏng chi tiêu vượt khỏi khoảng ngân sách lịch sử đều mang rủi ro ngoại suy cao và cần được cảnh báo rõ trước khi ra quyết định.",
  },
  {
    title: "Tách biệt quan sát và nhân quả",
    detail:
      "Khác biệt hiệu suất giữa các nhóm là cơ sở đặt giả thuyết tối ưu, không tự động là bằng chứng nhân quả tuyệt đối.",
  },
];


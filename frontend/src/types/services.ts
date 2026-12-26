/**
 * Public service catalog list item verified from GET /api/v1/public/services.
 * Kept strictly separate from PublicServiceDetail because list responses include `id`
 * whereas detail responses include `display_order` and omit `id`.
 */
export interface PublicServiceListItem {
  id: number;
  code: string;
  name: string;
  category: string;
  description: string;
  has_empirical_ml_dataset: boolean;
}

/**
 * Public service detail payload verified from GET /api/v1/public/services/{service_code}.
 */
export interface PublicServiceDetail {
  code: string;
  name: string;
  category: string;
  description: string;
  has_empirical_ml_dataset: boolean;
  display_order: number;
}


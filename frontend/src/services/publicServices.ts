import { ApiClientError, type ApiSuccessEnvelope } from "../types/api";
import type { PublicServiceDetail, PublicServiceListItem } from "../types/services";
import { apiRequest } from "./apiClient";

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isPublicServiceListItem(value: unknown): value is PublicServiceListItem {
  if (!isRecord(value)) return false;
  return (
    typeof value.id === "number" &&
    typeof value.code === "string" &&
    typeof value.name === "string" &&
    typeof value.category === "string" &&
    typeof value.description === "string" &&
    typeof value.has_empirical_ml_dataset === "boolean"
  );
}

function isPublicServiceDetail(value: unknown): value is PublicServiceDetail {
  if (!isRecord(value)) return false;
  return (
    typeof value.code === "string" &&
    typeof value.name === "string" &&
    typeof value.category === "string" &&
    typeof value.description === "string" &&
    typeof value.has_empirical_ml_dataset === "boolean" &&
    typeof value.display_order === "number"
  );
}

export async function getPublicServices(
  signal?: AbortSignal
): Promise<PublicServiceListItem[]> {
  const payload = await apiRequest<ApiSuccessEnvelope<unknown>>("/public/services", {
    method: "GET",
    signal,
    skipAuth: true,
  });

  if (!payload || payload.success !== true || !Array.isArray(payload.data)) {
    throw new ApiClientError({
      message: "Cấu trúc danh mục dịch vụ công khai không hợp lệ.",
      status: 200,
      code: "INVALID_RESPONSE",
    });
  }

  const validItems = payload.data.filter(isPublicServiceListItem);
  if (validItems.length !== payload.data.length) {
    throw new ApiClientError({
      message: "Một số mục dịch vụ trả về không khớp hợp đồng API.",
      status: 200,
      code: "INVALID_RESPONSE",
    });
  }

  return validItems;
}

export async function getPublicServiceDetail(
  serviceCode: string,
  signal?: AbortSignal
): Promise<PublicServiceDetail> {
  const encodedCode = encodeURIComponent(serviceCode.trim());
  const payload = await apiRequest<ApiSuccessEnvelope<unknown>>(
    `/public/services/${encodedCode}`,
    {
      method: "GET",
      signal,
      skipAuth: true,
    }
  );

  if (!payload || payload.success !== true || !isPublicServiceDetail(payload.data)) {
    throw new ApiClientError({
      message: "Cấu trúc chi tiết dịch vụ công khai không hợp lệ.",
      status: 200,
      code: "INVALID_RESPONSE",
    });
  }

  return payload.data;
}


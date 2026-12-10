// Phân trang danh sách alert cho UI (S12: UI từng dừng ở 200 alert, không báo bị cắt).
// Chỉ ghép các trang theo đúng thứ tự backend trả (Priority, Score, Event ID); không sắp xếp lại.

// Mỗi request tối đa 200 alert (backend giới hạn limit <= 500).
export const ALERT_PAGE_SIZE = 200;

export interface AlertPage<T> {
  items: T[];
  // Tổng số alert khớp bộ lọc theo header X-Total-Count; null nếu backend không gửi.
  total: number | null;
}

export type FetchAlertPage<T> = (offset: number, limit: number) => Promise<AlertPage<T>>;

// Tải tuần tự các trang từ offset 0 cho tới khi đủ `wanted` alert hoặc hết dữ liệu.
// Bỏ bản ghi trùng alert_id (offset có thể lệch khi alert mới đến giữa hai request).
export async function loadAlertWindow<T extends { alert_id: string }>(
  fetchPage: FetchAlertPage<T>,
  wanted: number,
  pageSize: number = ALERT_PAGE_SIZE
): Promise<AlertPage<T>> {
  const items: T[] = [];
  const seen = new Set<string>();
  let total: number | null = null;
  let offset = 0;
  while (items.length < wanted) {
    const limit = Math.min(pageSize, wanted - items.length);
    const page = await fetchPage(offset, limit);
    if (page.total !== null) total = page.total;
    for (const item of page.items) {
      if (!seen.has(item.alert_id)) {
        seen.add(item.alert_id);
        items.push(item);
      }
    }
    offset += page.items.length;
    if (page.items.length < limit) break;
    if (total !== null && offset >= total) break;
  }
  return { items, total };
}

// Nhãn khi danh sách đang hiển thị ít hơn tổng; null khi đã hiện đủ hoặc chưa biết tổng.
export function truncationLabel(shown: number, total: number | null): string | null {
  if (total === null || shown >= total) return null;
  return `Đang hiện ${shown}/${total} alert`;
}

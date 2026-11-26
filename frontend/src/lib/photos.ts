/** Фото механика для агента: уменьшаются в браузере, чтобы запрос к модели был лёгким. */

/** Сколько фото можно приложить к одному сообщению (как на бэкенде). */
export const MAX_PHOTOS = 3;
/** Длинная сторона фото после уменьшения: детали узла видны, запрос не тяжёлый. */
const MAX_SIDE_PX = 1280;
const JPEG_QUALITY = 0.8;

/** Файл изображения → превью и JPEG в base64 без префикса data:. */
export async function imageToBase64Jpeg(file: File): Promise<{ preview: string; base64: string }> {
  const bitmap = await createImageBitmap(file, { imageOrientation: "from-image" });
  const scale = Math.min(1, MAX_SIDE_PX / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(bitmap.width * scale);
  canvas.height = Math.round(bitmap.height * scale);
  const context = canvas.getContext("2d");
  if (context === null) throw new Error("canvas");
  context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close();
  const dataUrl = canvas.toDataURL("image/jpeg", JPEG_QUALITY);
  return { preview: dataUrl, base64: dataUrl.slice(dataUrl.indexOf(",") + 1) };
}

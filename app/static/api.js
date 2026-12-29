export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status; // 0 means that no response arrived
  }
}

async function send(actor, path, { method = "GET", params, body, headers, signal } = {}) {
  const query = params ? "?" + new URLSearchParams(params) : "";
  let response;
  try {
    response = await fetch(path + query, {
      method,
      signal,
      headers: {
        ...(actor && { "X-Actor": actor }),
        ...(body && { "Content-Type": "application/json" }),
        ...headers,
      },
      body: body && JSON.stringify(body),
    });
  } catch (error) {
    if (error.name === "AbortError") throw error;
    throw new ApiError("Could not reach the server.", 0);
  }
  if (!response.ok) {
    const detail = await response.json().catch(() => null);
    throw new ApiError(
      detail?.error?.message ?? `The server answered with status ${response.status}.`,
      response.status,
    );
  }
  return response;
}

const json = async (...args) => (await send(...args)).json();

export const getActors = () => json(null, "/api/actors");
export const getCertificates = (actor, params, signal) =>
  json(actor, "/api/certificates", { params, signal });
export const getCertificate = (actor, id) => json(actor, `/api/certificates/${id}`);
export const revokeCertificate = (actor, id) =>
  json(actor, `/api/certificates/${id}/revoke`, { method: "POST" });
export const getCourses = (actor) => json(actor, "/api/courses");
export const getCompletions = (actor, courseId, signal) =>
  json(actor, `/api/courses/${courseId}/completions`, { signal });
export const bulkIssue = (actor, courseId, key) =>
  json(actor, "/api/bulk-issues", {
    method: "POST",
    body: { course_id: courseId },
    headers: { "Idempotency-Key": key },
  });

export async function downloadCsv(actor, params) {
  const response = await send(actor, "/api/certificates/export.csv", { params });
  let blob;
  try {
    blob = await response.blob(); // rejects if the stream is cut off part-way
  } catch {
    throw new ApiError("The export was interrupted. No file was saved.", 0);
  }
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = /filename="(.+?)"/.exec(response.headers.get("Content-Disposition"))[1];
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 10_000);
}

export function newKey() {
  // Not crypto.randomUUID(): browsers offer it only on HTTPS or localhost.
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) =>
    b.toString(16).padStart(2, "0"),
  ).join("");
}

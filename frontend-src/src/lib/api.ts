import type {
  DiagnosisRequest,
  DiagnosisResponse,
  DiagnosisStage,
  ErrorResponse,
  HealthResponse,
  IndexRequest,
  IndexResponse,
  StageEvent,
} from "../types";

export class ApiError extends Error {
  readonly status: number | null;
  readonly code: string;
  readonly requestId: string | null;

  constructor(message: string, code = "request_failed", status: number | null = null, requestId: string | null = null) {
    super(message);
    this.name = "ApiError";
    this.code = code;
    this.status = status;
    this.requestId = requestId;
  }
}

function isErrorResponse(value: unknown): value is ErrorResponse {
  if (!value || typeof value !== "object") {
    return false;
  }
  return typeof (value as Partial<ErrorResponse>).detail === "string";
}

async function apiRequest<T>(
  path: string,
  init: RequestInit,
  token: string,
): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("Accept", "application/json");
  if (init.body) {
    headers.set("Content-Type", "application/json");
  }
  const trimmedToken = token.trim();
  if (trimmedToken) {
    headers.set("Authorization", `Bearer ${trimmedToken}`);
  }

  let response: Response;
  try {
    response = await fetch(path, { ...init, headers });
  } catch {
    throw new ApiError(
      "Unable to reach the TracePilot service. Check that the server is running.",
      "network_error",
    );
  }

  let payload: unknown = null;
  const contentType = response.headers.get("content-type") ?? "";
  if (contentType.includes("application/json")) {
    try {
      payload = await response.json();
    } catch {
      payload = null;
    }
  } else {
    try {
      payload = await response.text();
    } catch {
      payload = null;
    }
  }

  if (!response.ok) {
    if (isErrorResponse(payload)) {
      throw new ApiError(
        payload.detail,
        payload.code || `http_${response.status}`,
        response.status,
        payload.request_id ?? null,
      );
    }
    const fallback = typeof payload === "string" && payload.trim() ? payload.trim() : "Request failed";
    throw new ApiError(fallback, `http_${response.status}`, response.status);
  }

  return payload as T;
}

export function fetchHealth(): Promise<HealthResponse> {
  return apiRequest<HealthResponse>("/healthz", { method: "GET" }, "");
}

export function indexRepository(payload: IndexRequest, token: string): Promise<IndexResponse> {
  return apiRequest<IndexResponse>(
    "/api/v1/index",
    { method: "POST", body: JSON.stringify(payload) },
    token,
  );
}

export function diagnoseFailure(payload: DiagnosisRequest, token: string): Promise<DiagnosisResponse> {
  return apiRequest<DiagnosisResponse>(
    "/api/v1/diagnose",
    { method: "POST", body: JSON.stringify(payload) },
    token,
  );
}

const DIAGNOSIS_STAGES: DiagnosisStage[] = [
  "cloning",
  "indexing",
  "retrieving",
  "analyzing",
  "verifying",
  "reporting",
];

interface StreamFrame {
  type?: unknown;
  stage?: unknown;
  message?: unknown;
  elapsed_ms?: unknown;
  payload?: unknown;
  detail?: unknown;
  code?: unknown;
}

function isDiagnosisStage(value: unknown): value is DiagnosisStage {
  return (
    typeof value === "string" &&
    DIAGNOSIS_STAGES.includes(value as DiagnosisStage)
  );
}

async function parseErrorResponse(response: Response): Promise<ApiError> {
  const requestId = response.headers.get("x-request-id");
  let payload: unknown = null;
  try {
    const contentType = response.headers.get("content-type") ?? "";
    payload = contentType.includes("application/json")
      ? await response.json()
      : await response.text();
  } catch {
    payload = null;
  }
  if (isErrorResponse(payload)) {
    return new ApiError(
      payload.detail,
      payload.code || `http_${response.status}`,
      response.status,
      payload.request_id ?? requestId,
    );
  }
  const fallback =
    typeof payload === "string" && payload.trim()
      ? payload.trim()
      : "Request failed";
  return new ApiError(fallback, `http_${response.status}`, response.status, requestId);
}

export async function diagnoseStream(
  payload: DiagnosisRequest,
  token: string,
  onStage?: (event: StageEvent) => void,
): Promise<DiagnosisResponse> {
  if (typeof ReadableStream === "undefined" || typeof TextDecoder === "undefined") {
    return diagnoseFailure(payload, token);
  }

  const headers = new Headers();
  headers.set("Accept", "text/event-stream");
  headers.set("Content-Type", "application/json");
  const trimmedToken = token.trim();
  if (trimmedToken) {
    headers.set("Authorization", `Bearer ${trimmedToken}`);
  }

  let response: Response;
  try {
    response = await fetch("/api/v1/diagnose/stream", {
      method: "POST",
      headers,
      body: JSON.stringify(payload),
    });
  } catch {
    return diagnoseFailure(payload, token);
  }

  if (!response.ok) {
    if (response.status === 404 || response.status === 405) {
      return diagnoseFailure(payload, token);
    }
    throw await parseErrorResponse(response);
  }

  const contentType = response.headers.get("content-type") ?? "";
  if (!contentType.includes("text/event-stream") || !response.body) {
    return diagnoseFailure(payload, token);
  }
  if (typeof response.body.getReader !== "function") {
    return diagnoseFailure(payload, token);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  const requestId = response.headers.get("x-request-id");
  const state: { result: DiagnosisResponse | null; error: ApiError | null } = {
    result: null,
    error: null,
  };
  let buffer = "";

  const processBlock = (block: string): boolean => {
    const dataLines = block
      .split(/\r?\n/)
      .filter((line) => line.startsWith("data:"))
      .map((line) => line.slice(5).trimStart());
    if (dataLines.length === 0) {
      return false;
    }
    const data = dataLines.join("\n").trim();
    if (!data) {
      return false;
    }

    let parsed: unknown;
    try {
      parsed = JSON.parse(data);
    } catch {
      return false;
    }
    if (!parsed || typeof parsed !== "object") {
      return false;
    }
    const frame = parsed as StreamFrame;

    if (frame.type === "stage" && isDiagnosisStage(frame.stage)) {
      const elapsed =
        typeof frame.elapsed_ms === "number" && Number.isFinite(frame.elapsed_ms)
          ? Math.max(0, frame.elapsed_ms)
          : 0;
      onStage?.({
        type: "stage",
        stage: frame.stage,
        message: typeof frame.message === "string" ? frame.message : "",
        elapsed_ms: elapsed,
      });
      return false;
    }

    if (frame.type === "result" && frame.payload && typeof frame.payload === "object") {
      state.result = frame.payload as DiagnosisResponse;
      return true;
    }

    if (frame.type === "error") {
      const detail =
        typeof frame.detail === "string" && frame.detail.trim()
          ? frame.detail
          : "Streaming diagnosis failed";
      const code =
        typeof frame.code === "string" && frame.code.trim()
          ? frame.code
          : "stream_error";
      state.error = new ApiError(detail, code, response.status, requestId);
      return true;
    }
    return false;
  };

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) {
        break;
      }
      buffer = (buffer + decoder.decode(value, { stream: true })).replace(/\r\n/g, "\n");
      let boundary = buffer.indexOf("\n\n");
      while (boundary >= 0) {
        const block = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        const stop = processBlock(block);
        if (state.error) {
          throw state.error;
        }
        if (state.result) {
          try {
            await reader.cancel();
          } catch {
            // The stream may already be closed.
          }
          return state.result;
        }
        if (stop) {
          break;
        }
        boundary = buffer.indexOf("\n\n");
      }
    }

    buffer = (buffer + decoder.decode()).replace(/\r\n/g, "\n");
    if (buffer.trim()) {
      processBlock(buffer);
    }
  } catch (caught) {
    if (caught instanceof ApiError) {
      throw caught;
    }
    if (state.result) {
      return state.result;
    }
    throw new ApiError(
      "The diagnosis stream was interrupted. Check the TracePilot service and try again.",
      "stream_error",
      response.status,
      requestId,
    );
  } finally {
    try {
      reader.releaseLock();
    } catch {
      // Ignore readers that cannot release a lock after cancellation.
    }
  }

  if (state.error) {
    throw state.error;
  }
  if (state.result) {
    return state.result;
  }
  throw new ApiError(
    "The diagnosis stream ended before a result was returned.",
    "stream_incomplete",
    response.status,
    requestId,
  );
}

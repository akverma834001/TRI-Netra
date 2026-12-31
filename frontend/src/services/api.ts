import {
  User, Patient, ScreeningSession, EyeQuality,
  TelemedicineQueueItem, Referral, SyncStatus,
  OperationalSimResults, WorkflowStepName,
  WorkflowStateResponse, PatientLookupResult,
  PatientHistoryResponse, DemoStatus
} from '../types';

const API_BASE = (
  (import.meta as any).env?.VITE_API_URL ||
  (import.meta as any).env?.VITE_API_BASE_URL ||
  ((import.meta as any).env?.DEV ? "http://localhost:8000" : "")
).replace(/\/+$/, "");

// Bound network waits; never silently retry a write that might already have committed.
async function apiFetch(url: string, init: RequestInit = {}): Promise<Response> {
  const method = (init.method || 'GET').toUpperCase();
  const timeoutMs = method === 'GET' ? 45000 : 180000;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(url, { ...init, signal: controller.signal });
  } catch (error) {
    if (controller.signal.aborted) throw new Error('Backend response timed out. Refresh before retrying a write.');
    throw error;
  } finally {
    clearTimeout(timer);
  }
}

let authToken: string | null = localStorage.getItem('trinetra_token');

export const setAuthToken = (token: string | null, persist = true) => {
  authToken = token;
  if (token && persist) {
    localStorage.setItem('trinetra_token', token);
  } else {
    localStorage.removeItem('trinetra_token');
  }
};

const getHeaders = () => {
  const headers: Record<string, string> = {
    'Accept': 'application/json',
  };
  if (authToken) {
    headers['Authorization'] = `Bearer ${authToken}`;
  }
  return headers;
};

// Only successful JSON responses may enter application state. An HTTP error
// or SPA fallback document is not a patient record or an online sync status.
async function readJson(res: Response) {
  if (!res.ok) throw new Error(`Backend request failed (HTTP ${res.status}).`);
  try {
    return await res.json();
  } catch {
    throw new Error('Backend did not return valid JSON.');
  }
}

async function readArray(res: Response) {
  const data = await readJson(res);
  if (!Array.isArray(data)) throw new Error('Backend returned an invalid list.');
  return data;
}

function validateSyncStatus(data: any): SyncStatus {
  const network = data?.network;
  const metrics = data?.sync_metrics;
  if (!network || typeof network.mode !== 'string' || typeof network.status !== 'string' ||
      !metrics || !['pending_count', 'failed_count', 'synced_count', 'total_items'].every(
        key => typeof metrics[key] === 'number' && Number.isFinite(metrics[key]) && metrics[key] >= 0
      )) {
    throw new Error('Backend returned an incomplete sync status.');
  }
  return data;
}

export const api = {
  // Health
  getHealth: async () => {
    const res = await apiFetch(`${API_BASE}/health`);
    return readJson(res);
  },

  // Auth
  login: async (username: string, password: string, persist = false) => {
    const res = await apiFetch(`${API_BASE}/auth/login`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, password })
    });
    if (!res.ok) throw new Error('Invalid credentials');
    const data = await readJson(res);
    setAuthToken(data.access_token, persist);
    return data;
  },

  switchRole: async (role: string) => {
    const res = await apiFetch(`${API_BASE}/auth/switch-role?role=${role}`, {
      method: 'POST',
      headers: getHeaders()
    });
    const data = await readJson(res);
    setAuthToken(data.access_token);
    return data;
  },

  getMe: async (): Promise<User> => {
    let res = await apiFetch(`${API_BASE}/auth/me`, { headers: getHeaders() });
    if (res.status === 401 && authToken && import.meta.env.VITE_PUBLIC_DEMO === 'true') {
      setAuthToken(null);
      res = await apiFetch(`${API_BASE}/auth/me`, { headers: getHeaders() });
    }
    return readJson(res);
  },

  // Patients
  listPatients: async (search?: string): Promise<Patient[]> => {
    const url = search ? `${API_BASE}/patients?search=${encodeURIComponent(search)}` : `${API_BASE}/patients`;
    const res = await apiFetch(url, { headers: getHeaders() });
    return readArray(res);
  },

  createPatient: async (patient: Omit<Patient, 'id'>): Promise<Patient> => {
    const res = await apiFetch(`${API_BASE}/patients`, {
      method: 'POST',
      headers: { ...getHeaders(), 'Content-Type': 'application/json' },
      body: JSON.stringify(patient)
    });
    if (!res.ok) {
      const errData = await res.json().catch(() => ({ detail: 'Failed to register patient' }));
      const error: any = new Error(errData.detail || 'Failed to register patient');
      error.status = res.status;
      error.data = errData;
      throw error;
    }
    return readJson(res);
  },

  lookupPatientByPhone: async (phone: string): Promise<PatientLookupResult> => {
    const res = await apiFetch(`${API_BASE}/patients/lookup?phone=${encodeURIComponent(phone)}`, {
      headers: getHeaders()
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: 'Lookup failed' }));
      throw new Error(err.detail || 'Lookup failed');
    }
    return readJson(res);
  },

  getPatientHistory: async (patientId: string): Promise<PatientHistoryResponse> => {
    const res = await apiFetch(`${API_BASE}/patients/${encodeURIComponent(patientId)}/history`, {
      headers: getHeaders()
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: 'Failed to fetch patient history' }));
      throw new Error(err.detail || 'Failed to fetch patient history');
    }
    return readJson(res);
  },

  updatePatient: async (patientId: string, data: Partial<Patient>): Promise<Patient> => {
    const res = await apiFetch(`${API_BASE}/patients/${encodeURIComponent(patientId)}`, {
      method: 'PUT',
      headers: { ...getHeaders(), 'Content-Type': 'application/json' },
      body: JSON.stringify(data)
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: 'Failed to update patient' }));
      throw new Error(err.detail || 'Failed to update patient');
    }
    return readJson(res);
  },

  getPatient: async (id: string): Promise<Patient> => {
    const res = await apiFetch(`${API_BASE}/patients/${id}`, { headers: getHeaders() });
    if (!res.ok) throw new Error('Patient not found');
    return readJson(res);
  },

  // Screenings
  getScreeningSummary: async () => {
    const res = await apiFetch(`${API_BASE}/screenings/summary`, { headers: getHeaders() });
    const data = await readJson(res);
    const keys = ['unique_patients', 'bilaterally_analyzed', 'referred_sessions', 'ungradable_sessions', 'total_sessions'];
    if (!data || !keys.every(key => Number.isInteger(data[key]) && data[key] >= 0)) {
      throw new Error('Invalid dashboard summary.');
    }
    return data as { unique_patients: number; bilaterally_analyzed: number; referred_sessions: number; ungradable_sessions: number; total_sessions: number };
  },
  listScreenings: async (status?: string) => {
    const url = status ? `${API_BASE}/screenings?status=${status}` : `${API_BASE}/screenings`;
    const res = await apiFetch(url, { headers: getHeaders() });
    return readArray(res);
  },

  createScreening: async (patientId: string, facility: string = "PHC Rampur") => {
    if (!patientId || patientId === "undefined") {
      throw new Error("Cannot create screening session: Valid Patient ID is required.");
    }
    const formData = new FormData();
    formData.append("patient_id", patientId);
    formData.append("phc_facility", facility);
    const res = await apiFetch(`${API_BASE}/screenings`, {
      method: 'POST',
      headers: getHeaders(),
      body: formData
    });
    if (!res.ok) {
      const errData = await res.json().catch(() => ({ detail: 'Failed to create screening session' }));
      throw new Error(errData.detail || `Screening creation failed (${res.status})`);
    }
    return readJson(res);
  },

  // Authoritative Workflow Engine
  getWorkflowState: async (screeningId: string): Promise<WorkflowStateResponse> => {
    const res = await apiFetch(`${API_BASE}/screenings/${encodeURIComponent(screeningId)}/workflow-state`, {
      headers: getHeaders()
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: 'Failed to fetch workflow state' }));
      throw new Error(err.detail || 'Failed to fetch workflow state');
    }
    return readJson(res);
  },

  transitionWorkflow: async (screeningId: string, targetStep: WorkflowStepName, status?: string): Promise<WorkflowStateResponse> => {
    const res = await apiFetch(`${API_BASE}/screenings/${encodeURIComponent(screeningId)}/transition`, {
      method: 'POST',
      headers: { ...getHeaders(), 'Content-Type': 'application/json' },
      body: JSON.stringify({ target_step: targetStep, status })
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: 'Workflow transition rejected' }));
      throw new Error(err.detail || 'Workflow transition rejected');
    }
    return readJson(res);
  },

  markUnableToAssess: async (screeningId: string, reason: string) => {
    const res = await apiFetch(`${API_BASE}/screenings/${encodeURIComponent(screeningId)}/mark-unable-to-assess`, {
      method: 'POST',
      headers: { ...getHeaders(), 'Content-Type': 'application/json' },
      body: JSON.stringify({ reason })
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: 'Failed to mark unable to assess' }));
      throw new Error(err.detail || 'Failed to mark unable to assess');
    }
    return readJson(res);
  },

  completeDispatch: async (screeningId: string, payload: { phone?: string; delivery_method?: string; dispatch_notes?: string }) => {
    const res = await apiFetch(`${API_BASE}/screenings/${encodeURIComponent(screeningId)}/complete-dispatch`, {
      method: 'POST',
      headers: { ...getHeaders(), 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: 'Failed to complete dispatch' }));
      throw new Error(err.detail || 'Failed to complete dispatch');
    }
    return readJson(res);
  },

  // Demonstration Benchmark Controls
  getDemoStatus: async (): Promise<DemoStatus> => {
    const res = await apiFetch(`${API_BASE}/demo/status`, { headers: getHeaders() });
    if (!res.ok) throw new Error('Failed to get demo status');
    return readJson(res);
  },

  seedDemoData: async () => {
    const res = await apiFetch(`${API_BASE}/demo/seed`, {
      method: 'POST',
      headers: getHeaders()
    });
    if (!res.ok) throw new Error('Failed to seed demo data');
    return readJson(res);
  },

  clearDemoData: async () => {
    const res = await apiFetch(`${API_BASE}/demo/clear`, {
      method: 'POST',
      headers: getHeaders()
    });
    if (!res.ok) throw new Error('Failed to clear demo data');
    return readJson(res);
  },

  getScreening: async (id: string): Promise<ScreeningSession> => {
    const res = await apiFetch(`${API_BASE}/screenings/${id}`, { headers: getHeaders() });
    return readJson(res);
  },

  liveQualityGate: async (file: File): Promise<EyeQuality> => {
    const formData = new FormData();
    formData.append("file", file);
    const res = await apiFetch(`${API_BASE}/screenings/quality-gate`, {
      method: 'POST',
      body: formData
    });
    return readJson(res);
  },

  uploadEyeImage: async (screeningId: string, eye: 'OD' | 'OS', file: File) => {
    const formData = new FormData();
    formData.append("eye", eye);
    formData.append("file", file);
    const res = await apiFetch(`${API_BASE}/screenings/${screeningId}/upload-eye`, {
      method: 'POST',
      headers: getHeaders(),
      body: formData
    });
    return readJson(res);
  },

  // AI Pipeline
  analyzeImage: async (imageId: string) => {
    const res = await apiFetch(`${API_BASE}/ai/analyze-image/${imageId}`, {
      method: 'POST',
      headers: getHeaders()
    });
    return readJson(res);
  },

  analyzeScreening: async (screeningId: string) => {
    const res = await apiFetch(`${API_BASE}/ai/analyze-screening/${screeningId}`, {
      method: 'POST',
      headers: getHeaders()
    });
    return readJson(res);
  },

  // Clinical Review
  submitReview: async (screeningId: string, data: {
    decision: string;
    override_grade?: string;
    override_reason?: string;
    specialist_notes?: string;
  }) => {
    const res = await apiFetch(`${API_BASE}/reviews/${screeningId}`, {
      method: 'POST',
      headers: { ...getHeaders(), 'Content-Type': 'application/json' },
      body: JSON.stringify(data)
    });
    return readJson(res);
  },

  // Telemedicine
  getTelemedicineQueue: async (priority?: string): Promise<TelemedicineQueueItem[]> => {
    const url = priority ? `${API_BASE}/telemedicine/queue?priority=${priority}` : `${API_BASE}/telemedicine/queue`;
    const res = await apiFetch(url, { headers: getHeaders() });
    return readArray(res);
  },

  // Referrals
  listReferrals: async (priority?: string): Promise<Referral[]> => {
    const url = priority ? `${API_BASE}/referrals?priority=${priority}` : `${API_BASE}/referrals`;
    const res = await apiFetch(url, { headers: getHeaders() });
    return readArray(res);
  },

  generateReferral: async (screeningId: string, data?: any): Promise<Referral> => {
    const res = await apiFetch(`${API_BASE}/referrals/generate/${screeningId}`, {
      method: 'POST',
      headers: { ...getHeaders(), 'Content-Type': 'application/json' },
      body: JSON.stringify(data || {})
    });
    return readJson(res);
  },

  updateReferralStatus: async (referralId: string, status: string, scheduledDate?: string) => {
    const url = scheduledDate
      ? `${API_BASE}/referrals/${referralId}/status?status_val=${status}&scheduled_date=${encodeURIComponent(scheduledDate)}`
      : `${API_BASE}/referrals/${referralId}/status?status_val=${status}`;
    const res = await apiFetch(url, {
      method: 'PATCH',
      headers: getHeaders()
    });
    return readJson(res);
  },

  getPrintableReferralUrl: (referralId: string) => {
    return `${API_BASE}/referrals/${referralId}/printable`;
  },

  // Offline Sync & Network Simulation
  getSyncStatus: async (): Promise<SyncStatus> => {
    const res = await apiFetch(`${API_BASE}/sync/status`, { headers: getHeaders() });
    return validateSyncStatus(await readJson(res));
  },

  getSyncQueue: async () => {
    const res = await apiFetch(`${API_BASE}/sync/queue`, { headers: getHeaders() });
    return readArray(res);
  },

  triggerSync: async () => {
    const res = await apiFetch(`${API_BASE}/sync/trigger`, {
      method: 'POST',
      headers: getHeaders()
    });
    return readJson(res);
  },

  configureNetwork: async (config: {
    mode: string;
    bandwidth_kbps: number;
    packet_loss_rate: number;
    latency_ms: number;
  }) => {
    const res = await apiFetch(`${API_BASE}/simulation/network`, {
      method: 'POST',
      headers: { ...getHeaders(), 'Content-Type': 'application/json' },
      body: JSON.stringify(config)
    });
    return readJson(res);
  },

  // Operational Simulation
  runOperationalSimulation: async (params: {
    num_phcs: number;
    patients_per_day_per_phc: number;
    specialist_count: number;
    avg_specialist_review_min: number;
    network_bandwidth_kbps: number;
  }): Promise<OperationalSimResults> => {
    const res = await apiFetch(`${API_BASE}/simulation/operational`, {
      method: 'POST',
      headers: { ...getHeaders(), 'Content-Type': 'application/json' },
      body: JSON.stringify(params)
    });
    return readJson(res);
  },

  // Validation & Models
  getValidationMetrics: async () => {
    const res = await apiFetch(`${API_BASE}/validation/metrics`, { headers: getHeaders() });
    return readJson(res);
  },

  getErrorAnalysis: async () => {
    const res = await apiFetch(`${API_BASE}/validation/error-analysis`, { headers: getHeaders() });
    return readJson(res);
  },

  listModels: async () => {
    const res = await apiFetch(`${API_BASE}/training/models`, { headers: getHeaders() });
    return readJson(res);
  },

  listDatasets: async () => {
    const res = await apiFetch(`${API_BASE}/training/datasets`, { headers: getHeaders() });
    return readJson(res);
  },

  listExperiments: async () => {
    const res = await apiFetch(`${API_BASE}/training/experiments`, { headers: getHeaders() });
    return readJson(res);
  },

  flagActiveLearning: async (screeningId: string, reason: string) => {
    const res = await apiFetch(`${API_BASE}/training/flag-active-learning/${screeningId}?reason=${encodeURIComponent(reason)}`, {
      method: 'POST',
      headers: getHeaders()
    });
    return readJson(res);
  },

  // Devices & Audit
  listDevices: async () => {
    const res = await apiFetch(`${API_BASE}/devices`, { headers: getHeaders() });
    return readJson(res);
  },

  listAuditLogs: async (action?: string) => {
    const url = action ? `${API_BASE}/audit/logs?action=${action}` : `${API_BASE}/audit/logs`;
    const res = await apiFetch(url, { headers: getHeaders() });
    return readJson(res);
  },

  // Real-Time Acquisition & Forensics
  evaluateFrame: async (blob: Blob) => {
    const formData = new FormData();
    formData.append("file", blob, "frame.jpg");
    const res = await apiFetch(`${API_BASE}/realtime/evaluate-frame`, {
      method: 'POST',
      body: formData
    });
    if (!res.ok) throw new Error('Frame evaluation failed');
    return readJson(res);
  },

  autoCapture: async (formData: FormData) => {
    const res = await apiFetch(`${API_BASE}/realtime/auto-capture`, {
      method: 'POST',
      headers: getHeaders(),
      body: formData
    });
    if (!res.ok) throw new Error('Autonomous capture failed');
    return readJson(res);
  },

  fuseFrames: async (formData: FormData) => {
    const res = await apiFetch(`${API_BASE}/realtime/multi-frame-fuse`, {
      method: 'POST',
      headers: getHeaders(),
      body: formData
    });
    if (!res.ok) throw new Error('Multi-frame fusion failed');
    return readJson(res);
  },

  getForensics: async (screeningId: string, eye?: string) => {
    const url = eye
      ? `${API_BASE}/realtime/forensics/${screeningId}?eye=${eye}`
      : `${API_BASE}/realtime/forensics/${screeningId}`;
    const res = await apiFetch(url, { headers: getHeaders() });
    return readJson(res);
  },

  getReplay: async (screeningId: string) => {
    const res = await apiFetch(`${API_BASE}/realtime/replay/${screeningId}`, { headers: getHeaders() });
    return readJson(res);
  },

  getBenchmarks: async () => {
    const res = await apiFetch(`${API_BASE}/realtime/benchmarks`, { headers: getHeaders() });
    return readJson(res);
  },

  calibrateGeometry: async (formData: FormData) => {
    const res = await apiFetch(`${API_BASE}/realtime/calibrate-geometry`, {
      method: 'POST',
      headers: getHeaders(),
      body: formData
    });
    return readJson(res);
  },

  getCurationQueue: async () => readArray(await apiFetch(`${API_BASE}/training/curation-queue`, { headers: getHeaders() })),
  getResearchStatus: async () => readJson(await apiFetch(`${API_BASE}/research/status`, { headers: getHeaders() })),
  getResearchReport: async (id: string) => readJson(await apiFetch(`${API_BASE}/research/screenings/${encodeURIComponent(id)}/report`, { headers: getHeaders() })),
  sendResearchObservation: async (event: { event_id: string; screening_id: string; eye: string; reason: string }) =>
    readJson(await apiFetch(`${API_BASE}/research/observations`, { method: 'POST', headers: { ...getHeaders(), 'Content-Type': 'application/json' }, body: JSON.stringify(event) })),
  fetchRetinalImage: async (url: string) => {
    const expected = new URL(API_BASE || '/', location.origin);
    const target = new URL(url, location.origin);
    if (target.origin !== expected.origin || !target.pathname.startsWith(expected.pathname.replace(/\/$/, '') + '/storage/')) {
      throw new Error('Invalid retinal media URL');
    }
    const res = await apiFetch(target.toString(), { headers: getHeaders(), cache: 'no-store' });
    if (!res.ok || !(res.headers.get('content-type') || '').startsWith('image/')) throw new Error('Retinal image unavailable');
    return res.blob();
  },

  getImageUrl: (relPath: string) => {
    if (!relPath) return '';
    if (relPath.startsWith('http://') || relPath.startsWith('https://')) return relPath;
    let cleanPath = relPath.startsWith('/') ? relPath : `/${relPath}`;
    if (!cleanPath.startsWith('/storage/')) {
      cleanPath = `/storage${cleanPath}`;
    }
    return `${API_BASE}${cleanPath}`;
  }
};

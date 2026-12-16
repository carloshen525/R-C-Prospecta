// No browser em ambiente de produção, sempre utiliza rota relativa '/api/v1'
// para garantir que as requisições passem pelo proxy seguro do Next.js sem erro de Mixed Content ou localhost
function getApiBaseUrl(): string {
  if (typeof window !== "undefined") {
    if (window.location.hostname !== "localhost" && window.location.hostname !== "127.0.0.1") {
      return "/api/v1";
    }
  }
  const envUrl = process.env.NEXT_PUBLIC_API_URL;
  if (envUrl && !envUrl.includes("localhost:8000")) {
    return envUrl;
  }
  return "/api/v1";
}

const API_BASE_URL = getApiBaseUrl();

export async function fetchApi<T>(endpoint: string, options: RequestInit = {}): Promise<T> {
  const url = `${API_BASE_URL}${endpoint}`;
  const isFormData = typeof FormData !== "undefined" && options.body instanceof FormData;
  
  const headers: Record<string, string> = {
    ...(isFormData ? {} : { "Content-Type": "application/json" }),
    ...(options.headers as Record<string, string> || {}),
  };

  if (typeof window !== "undefined") {
    const token = localStorage.getItem("prospect_token");
    if (token) {
      headers["Authorization"] = `Bearer ${token}`;
    }
  }

  const method = (options.method || "GET").toUpperCase();
  const response = await fetch(url, {
    cache: method === "GET" ? "no-store" : undefined,
    ...options,
    headers,
  });

  if (!response.ok) {
    if (response.status === 401 && typeof window !== "undefined" && !window.location.pathname.startsWith("/login")) {
      localStorage.removeItem("prospect_token");
      window.location.href = "/login";
    }
    let errorMsg = `Erro ${response.status}: ${response.statusText}`;
    try {
      const errorJson = await response.json();
      if (typeof errorJson.detail === "string") {
        errorMsg = errorJson.detail;
      } else if (Array.isArray(errorJson.detail)) {
        errorMsg = errorJson.detail.map((d: any) => d.msg || JSON.stringify(d)).join("; ");
      } else if (errorJson.message) {
        errorMsg = typeof errorJson.message === "string" ? errorJson.message : JSON.stringify(errorJson.message);
      } else if (errorJson.detail) {
        errorMsg = JSON.stringify(errorJson.detail);
      }
    } catch {
      // ignore
    }
    throw new Error(errorMsg);
  }

  return response.json();
}

export const api = {
  // Auth
  login: (formData: URLSearchParams) =>
    fetch(`${API_BASE_URL}/auth/login`, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: formData.toString(),
    }).then(async r => {
      if (!r.ok) {
        let msg = "Credenciais inválidas";
        try {
          const j = await r.json();
          if (typeof j.detail === "string") msg = j.detail;
        } catch {}
        throw new Error(msg);
      }
      return r.json();
    }),

  getMe: () => fetchApi<any>("/auth/me"),

  // Dashboard
  getDashboard: () => fetchApi<any>("/dashboard"),

  // Extrator
  createExtractionJob: (data: any) =>
    fetchApi<any>("/extraction", { method: "POST", body: JSON.stringify(data) }),
  listExtractionJobs: () => fetchApi<any[]>("/extraction"),
  getExtractionJob: (id: number) => fetchApi<any>(`/extraction/${id}`),
  importExtractedLeads: (jobId: number, data: { selected_indices: number[]; campaign_id?: number }) =>
    fetchApi<any>(`/extraction/${jobId}/import`, {
      method: "POST",
      body: JSON.stringify(data),
    }),
  getExtractorStatus: () => fetchApi<any>("/extraction/status"),
  importExtractionFile: (file: File, campaignId?: number) => {
    const formData = new FormData();
    formData.append("file", file);
    if (campaignId) formData.append("campaign_id", String(campaignId));
    return fetchApi<any>("/extraction/import-file", { method: "POST", body: formData });
  },
  exportExtractionJob: async (jobId: number, selectedIndices?: number[]) => {
    const headers: Record<string, string> = {};
    if (typeof window !== "undefined") {
      const token = localStorage.getItem("prospect_token");
      if (token) headers["Authorization"] = `Bearer ${token}`;
    }
    const query = selectedIndices && selectedIndices.length > 0
      ? `?selected_indices=${selectedIndices.join(",")}`
      : "";
    const response = await fetch(`${API_BASE_URL}/extraction/${jobId}/export${query}`, { headers });
    if (!response.ok) {
      let errorMsg = `Erro ${response.status}: ${response.statusText}`;
      try {
        const errorJson = await response.json();
        if (typeof errorJson.detail === "string") errorMsg = errorJson.detail;
      } catch {
        // ignore
      }
      throw new Error(errorMsg);
    }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `prospectai-leads-${jobId}.json`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  },

  // Leads
  listLeads: (params: Record<string, any> = {}) => {
    const q = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") q.append(k, String(v));
    });
    return fetchApi<any>(`/leads?${q.toString()}`);
  },
  getLeadDetails: (id: number) => fetchApi<any>(`/leads/${id}`),
  createLead: (data: any) => fetchApi<any>("/leads", { method: "POST", body: JSON.stringify(data) }),
  updateLead: (id: number, data: any) => fetchApi<any>(`/leads/${id}`, { method: "PUT", body: JSON.stringify(data) }),
  bulkLeadAction: (data: any) => fetchApi<any>("/leads/bulk", { method: "POST", body: JSON.stringify(data) }),

  // Campanhas
  listCampaigns: () => fetchApi<any[]>("/campaigns"),
  createCampaign: (data: any) => fetchApi<any>("/campaigns", { method: "POST", body: JSON.stringify(data) }),
  getCampaign: (id: number) => fetchApi<any>(`/campaigns/${id}`),
  updateCampaign: (id: number, data: any) => fetchApi<any>(`/campaigns/${id}`, { method: "PUT", body: JSON.stringify(data) }),
  campaignAction: (id: number, action: string) =>
    fetchApi<any>(`/campaigns/${id}/action`, { method: "POST", body: JSON.stringify({ action }) }),
  dispatchCampaignNow: (id: number) =>
    fetchApi<any>(`/campaigns/${id}/dispatch`, { method: "POST" }),
  triggerMessageGeneration: (id: number) =>
    fetchApi<any>(`/campaigns/${id}/generate-messages`, { method: "POST" }),
  getCampaignLeads: (id: number) => fetchApi<any[]>(`/campaigns/${id}/leads`),
  getCampaignMessages: (id: number) => fetchApi<any[]>(`/campaigns/${id}/messages`),
  updateMessageContent: (messageId: number, finalContent: string) =>
    fetchApi<any>(`/campaigns/messages/${messageId}`, {
      method: "PUT",
      body: JSON.stringify({ final_content: finalContent }),
    }),

  // IA
  testAiConnection: (provider: string, apiKey?: string) =>
    fetchApi<any>("/ai/test-connection", {
      method: "POST",
      body: JSON.stringify({ provider, api_key: apiKey }),
    }),

  // Evolution WhatsApp
  testEvolutionConnection: (data: { url?: string; api_key?: string; instance?: string; provider?: string }) =>
    fetchApi<any>("/evolution/test-connection", {
      method: "POST",
      body: JSON.stringify({ provider: "evolution", ...data }),
    }),

  // Google Places
  testGooglePlacesConnection: (apiKey?: string) =>
    fetchApi<any>("/settings/test-google-places", {
      method: "POST",
      body: JSON.stringify({ api_key: apiKey }),
    }),

  // Conversas & Atendimento
  listConversations: (status?: string) => {
    const q = status ? `?status=${status}` : "";
    return fetchApi<any[]>(`/conversations${q}`);
  },
  getConversationDetail: (id: number) => fetchApi<any>(`/conversations/${id}`),
  sendConversationReply: (id: number, message: string) =>
    fetchApi<any>(`/conversations/${id}/reply`, {
      method: "POST",
      body: JSON.stringify({ message_content: message }),
    }),
  updateConversationStatus: (id: number, status: string) =>
    fetchApi<any>(`/conversations/${id}/status`, {
      method: "PUT",
      body: JSON.stringify({ status }),
    }),
  optOutConversation: (id: number) =>
    fetchApi<any>(`/conversations/${id}/opt-out`, { method: "POST" }),

  // Relatórios
  getReports: () => fetchApi<any>("/reports"),
  getExportCsvUrl: () => `${API_BASE_URL}/reports/export-csv`,

  // Configurações
  getSettings: () => fetchApi<any>("/settings"),
  updateSettings: (settingsObj: Record<string, any>) =>
    fetchApi<any>("/settings", {
      method: "PUT",
      body: JSON.stringify({ settings: settingsObj }),
    }),

  // Automação Contínua de Prospecção (Novo Arquitetura)
  getAutomationStatus: () => fetchApi<any>("/automation/status"),
  toggleAutomationStatus: (status: string) =>
    fetchApi<any>("/automation/toggle", {
      method: "POST",
      body: JSON.stringify({ status }),
    }),
  getAutomationPrompt: () => fetchApi<any>("/automation/prompt"),
  updateAutomationPrompt: (prompt: string) =>
    fetchApi<any>("/automation/prompt", {
      method: "PUT",
      body: JSON.stringify({ prompt }),
    }),
  resetAutomationPrompt: () =>
    fetchApi<any>("/automation/prompt/reset", { method: "POST" }),
  simulateMessage: (payload: {
    company_name: string;
    website_url?: string;
    contact_name?: string;
    city?: string;
    notes?: string;
    custom_prompt?: string;
  }) =>
    fetchApi<any>("/automation/simulate", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  getAutomationSettings: () => fetchApi<any>("/automation/settings"),
  updateAutomationSettings: (payload: any) =>
    fetchApi<any>("/automation/settings", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  getAutomationStats: () => fetchApi<any>("/automation/stats"),
  getAutomationQueue: () => fetchApi<any>("/automation/queue"),
  removeLeadFromQueue: (leadId: number) =>
    fetchApi<any>(`/automation/queue/${leadId}`, { method: "DELETE" }),
  dispatchAutomationNow: () =>
    fetchApi<any>("/automation/dispatch-now", { method: "POST" }),
  getAutomationHistory: () => fetchApi<any>("/automation/history"),

  // Tipo de serviço (Prospect AI): trafego | sites
  updateServiceType: (serviceType: string) =>
    fetchApi<any>("/settings/service-type", {
      method: "PUT",
      body: JSON.stringify({ service_type: serviceType }),
    }),

  // Instâncias WhatsApp (por usuário, com limite do plano)
  listInstances: () => fetchApi<any[]>("/instances"),
  createInstance: (data: { name: string; instance_name?: string; api_url?: string; api_key?: string }) =>
    fetchApi<any>("/instances", { method: "POST", body: JSON.stringify(data) }),
  updateInstance: (id: number, data: any) =>
    fetchApi<any>(`/instances/${id}`, { method: "PUT", body: JSON.stringify(data) }),
  deleteInstance: (id: number) =>
    fetchApi<any>(`/instances/${id}`, { method: "DELETE" }),
  setDefaultInstance: (id: number) =>
    fetchApi<any>(`/instances/${id}/default`, { method: "POST" }),
  testInstance: (id: number) =>
    fetchApi<any>(`/instances/${id}/test`, { method: "POST" }),
  getInstanceQrCode: (id: number) =>
    fetchApi<any>(`/instances/${id}/qrcode`),

  // Administração (somente administradores)
  getAdminStats: () => fetchApi<any>("/admin/stats"),
  listAdminUsers: (params?: { search?: string; status?: string; plan?: string; page?: number; page_size?: number }) => {
    const qs = new URLSearchParams();
    if (params?.search) qs.set("search", params.search);
    if (params?.status) qs.set("status", params.status);
    if (params?.plan) qs.set("plan", params.plan);
    if (params?.page) qs.set("page", String(params.page));
    if (params?.page_size) qs.set("page_size", String(params.page_size));
    const q = qs.toString();
    return fetchApi<any>(`/admin/users${q ? `?${q}` : ""}`);
  },
  createAdminUser: (data: any) =>
    fetchApi<any>("/admin/users", { method: "POST", body: JSON.stringify(data) }),
  updateAdminUser: (id: number, data: any) =>
    fetchApi<any>(`/admin/users/${id}`, { method: "PUT", body: JSON.stringify(data) }),
  deleteAdminUser: (id: number) =>
    fetchApi<any>(`/admin/users/${id}`, { method: "DELETE" }),
  resetAdminUserPassword: (id: number, password?: string) =>
    fetchApi<any>(`/admin/users/${id}/reset-password`, {
      method: "POST",
      body: JSON.stringify({ password: password || null }),
    }),
  toggleAdminUser: (id: number) =>
    fetchApi<any>(`/admin/users/${id}/toggle`, { method: "POST" }),
  setAdminInstanceLimit: (id: number, maxInstances: number) =>
    fetchApi<any>(`/admin/users/${id}/instances-limit`, {
      method: "PATCH",
      body: JSON.stringify({ max_instances: maxInstances }),
    }),
  listAdminInstances: (params?: { search?: string; page?: number; page_size?: number }) => {
    const qs = new URLSearchParams();
    if (params?.search) qs.set("search", params.search);
    if (params?.page) qs.set("page", String(params.page));
    if (params?.page_size) qs.set("page_size", String(params.page_size));
    const q = qs.toString();
    return fetchApi<any>(`/admin/instances${q ? `?${q}` : ""}`);
  },
};

"use client";

import { useEffect, useState } from "react";
import { Header } from "@/components/layout/Header";
import { api } from "@/lib/api";
import {
  Smartphone,
  Plus,
  Trash2,
  Star,
  RefreshCw,
  Loader2,
  X,
  CheckCircle2,
  AlertCircle,
  QrCode,
} from "lucide-react";

export default function InstanciasPage() {
  const [instances, setInstances] = useState<any[]>([]);
  const [user, setUser] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [showForm, setShowForm] = useState(false);
  const [saving, setSaving] = useState(false);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [qrData, setQrData] = useState<any>(null);
  const [form, setForm] = useState({
    name: "",
    instance_name: "",
    api_url: "",
    api_key: "",
  });

  async function loadAll() {
    setLoading(true);
    setError(null);
    try {
      const [list, me] = await Promise.all([api.listInstances(), api.getMe()]);
      setInstances(list || []);
      setUser(me);
    } catch (err: any) {
      setError(err.message || "Erro ao carregar instâncias");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadAll();
  }, []);

  // Enquanto o QR Code está aberto, verifica se a instância conectou
  useEffect(() => {
    if (!qrData?.instance?.id || qrData?.connected) return;
    const interval = setInterval(async () => {
      try {
        const updated = await api.testInstance(qrData.instance.id);
        if (String(updated?.status).toLowerCase() === "conectado") {
          setQrData(null);
          setSuccess("Instância conectada ao WhatsApp com sucesso!");
          await loadAll();
        }
      } catch {
        // segue aguardando leitura do QR
      }
    }, 4000);
    return () => clearInterval(interval);
  }, [qrData]);

  const limit = user?.max_instances ?? 1;
  const atLimit = instances.length >= limit;

  async function handleCreate(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    setError(null);
    setSuccess(null);
    try {
      const created = await api.createInstance({
        name: form.name.trim(),
        instance_name: form.instance_name.trim() || undefined,
        api_url: form.api_url.trim() || undefined,
        api_key: form.api_key.trim() || undefined,
      });
      setSuccess("Instância cadastrada com sucesso.");
      setForm({ name: "", instance_name: "", api_url: "", api_key: "" });
      setShowForm(false);
      await loadAll();
      // Abre automaticamente o QR Code da Evolution para conectar a nova instância
      if (created?.id) {
        await handleQr(created);
      }
    } catch (err: any) {
      setError(err.message || "Erro ao criar instância");
    } finally {
      setSaving(false);
    }
  }

  async function handleTest(inst: any) {
    setBusyId(inst.id);
    try {
      await api.testInstance(inst.id);
      await loadAll();
    } catch (err: any) {
      setError(err.message || "Erro ao testar instância");
    } finally {
      setBusyId(null);
    }
  }

  async function handleDefault(inst: any) {
    setBusyId(inst.id);
    try {
      await api.setDefaultInstance(inst.id);
      await loadAll();
    } catch (err: any) {
      setError(err.message || "Erro ao definir padrão");
    } finally {
      setBusyId(null);
    }
  }

  async function handleDelete(inst: any) {
    if (!confirm(`Remover a instância "${inst.name}"?`)) return;
    setBusyId(inst.id);
    try {
      await api.deleteInstance(inst.id);
      await loadAll();
    } catch (err: any) {
      setError(err.message || "Erro ao remover instância");
    } finally {
      setBusyId(null);
    }
  }

  async function handleQr(inst: any) {
    setBusyId(inst.id);
    setError(null);
    try {
      const data = await api.getInstanceQrCode(inst.id);
      if (data?.connected) {
        setQrData(null);
        setSuccess(data.message || "Instância já conectada ao WhatsApp.");
        await loadAll();
        return;
      }
      setQrData({ ...data, instance: inst });
    } catch (err: any) {
      setQrData(null);
      setError(err.message || "Erro ao obter QR Code");
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="flex-1 flex flex-col">
      <Header
        title="Instâncias WhatsApp"
        description="Cada usuário gerencia suas próprias instâncias dentro do limite do plano"
        actions={
          <div className="flex items-center gap-2">
            <button
              onClick={loadAll}
              className="py-1.5 px-3 bg-white border border-slate-200 hover:bg-slate-50 text-slate-700 text-xs font-medium rounded-lg flex items-center gap-1.5"
            >
              <RefreshCw className="w-3.5 h-3.5" /> Atualizar
            </button>
            <button
              onClick={() => setShowForm((v) => !v)}
              disabled={atLimit}
              title={atLimit ? "Você atingiu o limite de instâncias do seu plano." : ""}
              className="py-1.5 px-4 bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold rounded-lg flex items-center gap-1.5 disabled:opacity-50"
            >
              <Plus className="w-4 h-4" /> Nova instância
            </button>
          </div>
        }
      />

      <main className="flex-1 p-6 space-y-5 max-w-5xl w-full mx-auto">
        {error && (
          <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-red-700 text-xs flex items-center justify-between">
            <span>{error}</span>
            <button onClick={() => setError(null)}><X className="w-4 h-4" /></button>
          </div>
        )}
        {success && (
          <div className="p-3 rounded-lg bg-emerald-50 border border-emerald-200 text-emerald-800 text-xs flex items-center justify-between">
            <span>{success}</span>
            <button onClick={() => setSuccess(null)}><X className="w-4 h-4" /></button>
          </div>
        )}

        <div className="bg-white border border-slate-200 rounded-xl p-5 flex items-center justify-between text-xs">
          <div className="flex items-center gap-2 text-slate-700">
            <Smartphone className="w-4 h-4 text-emerald-600" />
            <span>
              Instâncias utilizadas: <strong>{instances.length}</strong> de <strong>{limit}</strong>
            </span>
          </div>
          {atLimit && (
            <span className="text-amber-700 bg-amber-50 border border-amber-200 px-2.5 py-1 rounded-md font-medium">
              Você atingiu o limite de instâncias do seu plano.
            </span>
          )}
        </div>

        {showForm && !atLimit && (
          <form onSubmit={handleCreate} className="bg-white border border-emerald-200 rounded-xl p-5 space-y-4 text-xs">
            <h2 className="text-sm font-semibold text-slate-900">Nova instância</h2>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div>
                <label className="block text-slate-600 mb-1">Nome *</label>
                <input
                  required
                  value={form.name}
                  onChange={(e) => setForm({ ...form, name: e.target.value })}
                  placeholder="Ex.: Comercial"
                  className="w-full px-3 py-2 border border-slate-200 rounded-lg"
                />
              </div>
              <div>
                <label className="block text-slate-600 mb-1">Identificador na Evolution (opcional)</label>
                <input
                  value={form.instance_name}
                  onChange={(e) => setForm({ ...form, instance_name: e.target.value })}
                  placeholder="ex: empresa_comercial"
                  className="w-full px-3 py-2 border border-slate-200 rounded-lg"
                />
              </div>
              <div>
                <label className="block text-slate-600 mb-1">URL da Evolution (opcional)</label>
                <input
                  value={form.api_url}
                  onChange={(e) => setForm({ ...form, api_url: e.target.value })}
                  placeholder="Usa a URL configurada nas Configurações"
                  className="w-full px-3 py-2 border border-slate-200 rounded-lg"
                />
              </div>
              <div>
                <label className="block text-slate-600 mb-1">API Key (opcional)</label>
                <input
                  type="password"
                  value={form.api_key}
                  onChange={(e) => setForm({ ...form, api_key: e.target.value })}
                  placeholder="Usa a chave configurada nas Configurações"
                  className="w-full px-3 py-2 border border-slate-200 rounded-lg"
                />
              </div>
            </div>
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setShowForm(false)} className="px-4 py-2 rounded-lg border border-slate-200 text-slate-700 hover:bg-slate-50">
                Cancelar
              </button>
              <button type="submit" disabled={saving || !form.name.trim()} className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-semibold disabled:opacity-50">
                {saving ? "Salvando..." : "Salvar instância"}
              </button>
            </div>
          </form>
        )}

        {loading ? (
          <div className="flex items-center justify-center py-16 text-slate-500 text-sm gap-2">
            <Loader2 className="w-4 h-4 animate-spin" /> Carregando...
          </div>
        ) : instances.length === 0 ? (
          <div className="bg-white border border-slate-200 rounded-xl p-10 text-center text-sm text-slate-500">
            Nenhuma instância cadastrada ainda. Configure a Evolution API nas Configurações e crie sua primeira instância.
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {instances.map((inst) => (
              <div key={inst.id} className="bg-white border border-slate-200 rounded-xl p-5 shadow-xs">
                <div className="flex items-start justify-between">
                  <div>
                    <div className="flex items-center gap-2">
                      <h3 className="text-sm font-semibold text-slate-900">{inst.name}</h3>
                      {inst.is_default && (
                        <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200">
                          Padrão
                        </span>
                      )}
                    </div>
                    <p className="text-[11px] text-slate-500 font-mono mt-0.5">{inst.instance_name}</p>
                  </div>
                  <span
                    className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-semibold border ${
                      String(inst.status).toLowerCase() === "conectado"
                        ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                        : "bg-slate-100 text-slate-600 border-slate-200"
                    }`}
                  >
                    {String(inst.status).toLowerCase() === "conectado" ? (
                      <CheckCircle2 className="w-3 h-3" />
                    ) : (
                      <AlertCircle className="w-3 h-3" />
                    )}
                    {inst.status}
                  </span>
                </div>

                <div className="flex items-center gap-2 mt-4 text-[11px]">
                  <button
                    onClick={() => handleQr(inst)}
                    disabled={busyId === inst.id}
                    className="px-2.5 py-1.5 rounded-lg border border-slate-200 hover:bg-slate-50 text-slate-700 flex items-center gap-1 disabled:opacity-50"
                  >
                    <QrCode className="w-3.5 h-3.5" /> Conectar / QR
                  </button>
                  <button
                    onClick={() => handleTest(inst)}
                    disabled={busyId === inst.id}
                    className="px-2.5 py-1.5 rounded-lg border border-slate-200 hover:bg-slate-50 text-slate-700 flex items-center gap-1 disabled:opacity-50"
                  >
                    {busyId === inst.id ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RefreshCw className="w-3.5 h-3.5" />}
                    Testar
                  </button>
                  {!inst.is_default && (
                    <button
                      onClick={() => handleDefault(inst)}
                      disabled={busyId === inst.id}
                      className="px-2.5 py-1.5 rounded-lg border border-slate-200 hover:bg-slate-50 text-slate-700 flex items-center gap-1 disabled:opacity-50"
                    >
                      <Star className="w-3.5 h-3.5" /> Padrão
                    </button>
                  )}
                  <button
                    onClick={() => handleDelete(inst)}
                    disabled={busyId === inst.id}
                    className="px-2.5 py-1.5 rounded-lg border border-red-200 hover:bg-red-50 text-red-700 flex items-center gap-1 disabled:opacity-50 ml-auto"
                  >
                    <Trash2 className="w-3.5 h-3.5" /> Remover
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}

        {qrData && (
          <div className="fixed inset-0 z-50 bg-slate-900/40 backdrop-blur-sm flex items-center justify-center p-4">
            <div className="bg-white rounded-2xl shadow-xl border border-slate-200 w-full max-w-md p-5">
              <div className="flex items-center justify-between mb-3">
                <h3 className="text-sm font-semibold text-slate-900">
                  Conectar instância: {qrData.instance?.name}
                </h3>
                <button onClick={() => setQrData(null)} className="p-1 text-slate-400 hover:text-slate-700">
                  <X className="w-4 h-4" />
                </button>
              </div>
              {(qrData.base64 || qrData.qrcode?.base64) ? (
                <img
                  src={(qrData.base64 || qrData.qrcode?.base64).startsWith("data:")
                    ? (qrData.base64 || qrData.qrcode?.base64)
                    : `data:image/png;base64,${qrData.base64 || qrData.qrcode?.base64}`}
                  alt="QR Code"
                  className="w-64 h-64 mx-auto bg-white rounded-lg border border-slate-100"
                />
              ) : (qrData.code || qrData.qrcode?.code) ? (
                <p className="text-sm text-center text-slate-700 break-all">
                  Código do QR: <strong>{qrData.code || qrData.qrcode?.code}</strong>
                </p>
              ) : qrData.pairingCode ? (
                <p className="text-sm text-center text-slate-700">
                  Código de pareamento: <strong>{qrData.pairingCode}</strong>
                </p>
              ) : (
                <pre className="text-[10px] bg-slate-50 p-3 rounded-lg overflow-auto max-h-64">
                  {JSON.stringify(qrData, null, 2)}
                </pre>
              )}
              <p className="text-[11px] text-slate-500 mt-3 text-center">
                Abra o WhatsApp no celular → Dispositivos conectados → Conectar dispositivo e escaneie o QR Code.
                A tela detecta a conexão automaticamente.
              </p>
              <div className="flex justify-center mt-3">
                <button
                  type="button"
                  onClick={() => handleQr(qrData.instance)}
                  disabled={busyId === qrData.instance?.id}
                  className="px-3 py-1.5 text-[11px] rounded-lg border border-slate-200 hover:bg-slate-50 text-slate-700 flex items-center gap-1 disabled:opacity-50"
                >
                  {busyId === qrData.instance?.id ? (
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  ) : (
                    <RefreshCw className="w-3.5 h-3.5" />
                  )}
                  Atualizar QR Code
                </button>
              </div>
            </div>
          </div>
        )}
      </main>
    </div>
  );
}

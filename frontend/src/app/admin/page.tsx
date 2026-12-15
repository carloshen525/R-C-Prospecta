"use client";

import { useEffect, useState } from "react";
import { Header } from "@/components/layout/Header";
import { api } from "@/lib/api";
import {
  LayoutDashboard,
  Users,
  Smartphone,
  Plus,
  Search,
  Pencil,
  Trash2,
  KeyRound,
  Ban,
  CheckCircle2,
  Loader2,
  X,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";

const PLANS = ["basico", "profissional", "enterprise"];

type ModalMode = null | "create" | "edit" | "limit" | "password" | "delete";

export default function AdminPage() {
  const [tab, setTab] = useState<"overview" | "users" | "instances">("overview");
  const [stats, setStats] = useState<any>(null);
  const [usersData, setUsersData] = useState<{ total: number; page: number; pages: number; items: any[] }>({
    total: 0,
    page: 1,
    pages: 1,
    items: [],
  });
  const [instancesData, setInstancesData] = useState<{ total: number; items: any[] }>({ total: 0, items: [] });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [page, setPage] = useState(1);

  const [modal, setModal] = useState<ModalMode>(null);
  const [selectedUser, setSelectedUser] = useState<any>(null);
  const [saving, setSaving] = useState(false);
  const [feedback, setFeedback] = useState<string | null>(null);

  const [form, setForm] = useState({
    full_name: "",
    email: "",
    password: "",
    plan: "basico",
    is_active: true,
    max_instances: 1,
    is_superuser: false,
    service_type: "trafego",
  });
  const [limitValue, setLimitValue] = useState(1);
  const [newPassword, setNewPassword] = useState("");

  async function loadStats() {
    try {
      const s = await api.getAdminStats();
      setStats(s);
    } catch (err: any) {
      setError(err.message || "Erro ao carregar estatísticas");
    }
  }

  async function loadUsers(targetPage = page) {
    try {
      const res = await api.listAdminUsers({
        search: search || undefined,
        status: statusFilter || undefined,
        page: targetPage,
        page_size: 10,
      });
      setUsersData(res);
      setPage(res.page || targetPage);
    } catch (err: any) {
      setError(err.message || "Erro ao carregar usuários");
    }
  }

  async function loadInstances() {
    try {
      const res = await api.listAdminInstances({ page: 1, page_size: 100 });
      setInstancesData(res);
    } catch (err: any) {
      setError(err.message || "Erro ao carregar instâncias");
    }
  }

  async function loadAll() {
    setLoading(true);
    setError(null);
    await Promise.all([loadStats(), loadUsers(page), loadInstances()]);
    setLoading(false);
  }

  useEffect(() => {
    loadAll();
  }, []);

  async function applyFilters(e?: React.FormEvent) {
    e?.preventDefault();
    setPage(1);
    await loadUsers(1);
  }

  function openCreate() {
    setForm({
      full_name: "",
      email: "",
      password: "",
      plan: "basico",
      is_active: true,
      max_instances: 1,
      is_superuser: false,
      service_type: "trafego",
    });
    setModal("create");
  }

  function openEdit(user: any) {
    setSelectedUser(user);
    setForm({
      full_name: user.full_name || "",
      email: user.email || "",
      password: "",
      plan: user.plan || "basico",
      is_active: !!user.is_active,
      max_instances: user.max_instances ?? 1,
      is_superuser: !!user.is_superuser,
      service_type: user.service_type || "trafego",
    });
    setModal("edit");
  }

  function openLimit(user: any) {
    setSelectedUser(user);
    setLimitValue(user.max_instances ?? 1);
    setModal("limit");
  }

  function openPassword(user: any) {
    setSelectedUser(user);
    setNewPassword("");
    setModal("password");
  }

  function openDelete(user: any) {
    setSelectedUser(user);
    setModal("delete");
  }

  async function submitModal(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    setFeedback(null);
    try {
      if (modal === "create") {
        await api.createAdminUser({
          full_name: form.full_name,
          email: form.email,
          password: form.password,
          plan: form.plan,
          is_active: form.is_active,
          max_instances: Number(form.max_instances),
          is_superuser: form.is_superuser,
          service_type: form.service_type,
        });
        setFeedback("Usuário criado com sucesso.");
      } else if (modal === "edit" && selectedUser) {
        const payload: any = {
          full_name: form.full_name,
          email: form.email,
          plan: form.plan,
          is_active: form.is_active,
          max_instances: Number(form.max_instances),
          is_superuser: form.is_superuser,
          service_type: form.service_type,
        };
        if (form.password.trim()) payload.password = form.password.trim();
        await api.updateAdminUser(selectedUser.id, payload);
        setFeedback("Usuário atualizado com sucesso.");
      } else if (modal === "limit" && selectedUser) {
        await api.setAdminInstanceLimit(selectedUser.id, Number(limitValue));
        setFeedback("Limite de instâncias atualizado.");
      } else if (modal === "password" && selectedUser) {
        const res = await api.resetAdminUserPassword(selectedUser.id, newPassword.trim() || undefined);
        if (res.temporary_password) {
          setFeedback(`Nova senha gerada: ${res.temporary_password}`);
          setSaving(false);
          return;
        }
        setFeedback("Senha redefinida com sucesso.");
      } else if (modal === "delete" && selectedUser) {
        await api.deleteAdminUser(selectedUser.id);
        setFeedback("Usuário excluído com sucesso.");
      }
      setModal(null);
      await loadAll();
    } catch (err: any) {
      setError(err.message || "Erro ao salvar");
    } finally {
      setSaving(false);
    }
  }

  async function handleToggle(user: any) {
    try {
      await api.toggleAdminUser(user.id);
      await loadAll();
    } catch (err: any) {
      setError(err.message || "Erro ao alterar status");
    }
  }

  function formatDate(value?: string | null) {
    if (!value) return "—";
    try {
      return new Date(value).toLocaleDateString("pt-BR", { day: "2-digit", month: "2-digit", year: "numeric" });
    } catch {
      return "—";
    }
  }

  function formatDateTime(value?: string | null) {
    if (!value) return "—";
    try {
      return new Date(value).toLocaleString("pt-BR", {
        day: "2-digit",
        month: "2-digit",
        year: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
      });
    } catch {
      return "—";
    }
  }

  const cards = [
    { label: "Total de Usuários", value: stats?.total_users ?? "—" },
    { label: "Usuários Ativos", value: stats?.active_users ?? "—" },
    { label: "Usuários Inativos", value: stats?.inactive_users ?? "—" },
    { label: "Total de Instâncias", value: stats?.total_instances ?? "—" },
    { label: "Instâncias Online", value: stats?.online_instances ?? "—" },
    { label: "Instâncias Offline", value: stats?.offline_instances ?? "—" },
    { label: "Prospecções Realizadas", value: stats?.total_prospects ?? "—" },
    { label: "Mensagens Enviadas", value: stats?.total_messages_sent ?? "—" },
  ];

  return (
    <div className="flex-1 flex flex-col">
      <Header
        title="Administração"
        description="Gestão de usuários, planos, instâncias e visão geral do SaaS"
        actions={
          <button
            onClick={loadAll}
            className="py-1.5 px-3 bg-white border border-slate-200 hover:bg-slate-50 text-slate-700 text-xs font-medium rounded-lg flex items-center gap-1.5"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Atualizar
          </button>
        }
      />

      <main className="flex-1 p-6 space-y-5 max-w-7xl w-full mx-auto">
        {error && (
          <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-red-700 text-xs flex items-center justify-between">
            <span>{error}</span>
            <button onClick={() => setError(null)}><X className="w-4 h-4" /></button>
          </div>
        )}
        {feedback && (
          <div className="p-3 rounded-lg bg-emerald-50 border border-emerald-200 text-emerald-800 text-xs flex items-center justify-between">
            <span>{feedback}</span>
            <button onClick={() => setFeedback(null)}><X className="w-4 h-4" /></button>
          </div>
        )}

        {/* Tabs */}
        <div className="flex items-center gap-2 border-b border-slate-200">
          {[
            { id: "overview", label: "Visão Geral", icon: LayoutDashboard },
            { id: "users", label: "Usuários", icon: Users },
            { id: "instances", label: "Instâncias", icon: Smartphone },
          ].map((item) => {
            const Icon = item.icon;
            const active = tab === item.id;
            return (
              <button
                key={item.id}
                onClick={() => setTab(item.id as any)}
                className={`px-4 py-2.5 text-sm font-medium flex items-center gap-2 border-b-2 -mb-px transition-colors ${
                  active
                    ? "border-emerald-600 text-emerald-700"
                    : "border-transparent text-slate-500 hover:text-slate-800"
                }`}
              >
                <Icon className="w-4 h-4" />
                {item.label}
              </button>
            );
          })}
        </div>

        {loading ? (
          <div className="flex items-center justify-center py-16 text-slate-500 text-sm gap-2">
            <Loader2 className="w-4 h-4 animate-spin" /> Carregando...
          </div>
        ) : (
          <>
            {tab === "overview" && (
              <div className="space-y-6">
                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
                  {cards.map((c) => (
                    <div key={c.label} className="bg-white border border-slate-200 rounded-xl p-5 shadow-xs">
                      <p className="text-[11px] uppercase tracking-wide text-slate-500 font-medium">{c.label}</p>
                      <p className="text-2xl font-bold text-slate-900 mt-1">{c.value}</p>
                    </div>
                  ))}
                </div>
                <div className="bg-white border border-slate-200 rounded-xl p-5">
                  <div className="flex items-center gap-2 text-sm font-semibold text-slate-800 mb-2">
                    <ShieldCheck className="w-4 h-4 text-emerald-600" />
                    Painel Administrativo
                  </div>
                  <p className="text-xs text-slate-600 leading-relaxed">
                    Cada usuário possui um ambiente isolado com leads, conversas, campanhas, configurações e
                    instâncias WhatsApp próprias. Use as abas acima para gerenciar contas, planos e limites.
                  </p>
                </div>
              </div>
            )}

            {tab === "users" && (
              <div className="space-y-4">
                <div className="flex flex-col md:flex-row md:items-center md:justify-between gap-3">
                  <form onSubmit={applyFilters} className="flex flex-wrap items-center gap-2">
                    <div className="relative">
                      <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                      <input
                        value={search}
                        onChange={(e) => setSearch(e.target.value)}
                        placeholder="Buscar nome ou e-mail"
                        className="pl-9 pr-3 py-2 text-xs border border-slate-200 rounded-lg bg-white w-64 focus:outline-none focus:ring-2 focus:ring-emerald-500/20"
                      />
                    </div>
                    <select
                      value={statusFilter}
                      onChange={(e) => setStatusFilter(e.target.value)}
                      className="px-3 py-2 text-xs border border-slate-200 rounded-lg bg-white"
                    >
                      <option value="">Todos os status</option>
                      <option value="ativo">Ativos</option>
                      <option value="inativo">Inativos</option>
                    </select>
                    <button
                      type="submit"
                      className="px-3 py-2 text-xs font-medium bg-slate-900 text-white rounded-lg hover:bg-slate-800"
                    >
                      Filtrar
                    </button>
                  </form>

                  <button
                    onClick={openCreate}
                    className="px-4 py-2 text-xs font-semibold bg-emerald-600 hover:bg-emerald-700 text-white rounded-lg flex items-center gap-1.5 self-start"
                  >
                    <Plus className="w-4 h-4" /> Novo Usuário
                  </button>
                </div>

                <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
                  <div className="overflow-x-auto">
                    <table className="w-full text-xs">
                      <thead className="bg-slate-50 text-slate-600 uppercase text-[10px] tracking-wider">
                        <tr>
                          <th className="text-left px-4 py-3">Nome</th>
                          <th className="text-left px-4 py-3">E-mail</th>
                          <th className="text-left px-4 py-3">Plano</th>
                          <th className="text-left px-4 py-3">Status</th>
                          <th className="text-left px-4 py-3">Instâncias</th>
                          <th className="text-left px-4 py-3">Criação</th>
                          <th className="text-left px-4 py-3">Último acesso</th>
                          <th className="text-right px-4 py-3">Ações</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {usersData.items.length === 0 && (
                          <tr>
                            <td colSpan={8} className="text-center py-8 text-slate-500">Nenhum usuário encontrado.</td>
                          </tr>
                        )}
                        {usersData.items.map((u) => (
                          <tr key={u.id} className="hover:bg-slate-50/60">
                            <td className="px-4 py-3">
                              <div className="font-medium text-slate-900">{u.full_name}</div>
                              <div className="text-[10px] text-slate-500">
                                {u.is_superuser ? "Administrador" : "Usuário"} • {u.service_type === "sites" ? "Venda de Sites" : "Gestão de Tráfego"}
                              </div>
                            </td>
                            <td className="px-4 py-3 text-slate-600">{u.email}</td>
                            <td className="px-4 py-3 capitalize text-slate-700">{u.plan}</td>
                            <td className="px-4 py-3">
                              <span
                                className={`inline-flex px-2 py-0.5 rounded-full text-[10px] font-semibold ${
                                  u.is_active
                                    ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                                    : "bg-red-50 text-red-700 border border-red-200"
                                }`}
                              >
                                {u.is_active ? "Ativo" : "Inativo"}
                              </span>
                            </td>
                            <td className="px-4 py-3 text-slate-700">
                              {u.instances_count} / {u.max_instances}
                            </td>
                            <td className="px-4 py-3 text-slate-600">{formatDate(u.created_at)}</td>
                            <td className="px-4 py-3 text-slate-600">{formatDateTime(u.last_login_at)}</td>
                            <td className="px-4 py-3">
                              <div className="flex items-center justify-end gap-1">
                                <button onClick={() => openEdit(u)} title="Editar" className="p-1.5 rounded-md text-slate-500 hover:text-slate-900 hover:bg-slate-100">
                                  <Pencil className="w-3.5 h-3.5" />
                                </button>
                                <button onClick={() => openLimit(u)} title="Limite de instâncias" className="p-1.5 rounded-md text-slate-500 hover:text-slate-900 hover:bg-slate-100">
                                  <Smartphone className="w-3.5 h-3.5" />
                                </button>
                                <button onClick={() => openPassword(u)} title="Resetar senha" className="p-1.5 rounded-md text-slate-500 hover:text-slate-900 hover:bg-slate-100">
                                  <KeyRound className="w-3.5 h-3.5" />
                                </button>
                                <button onClick={() => handleToggle(u)} title={u.is_active ? "Suspender" : "Ativar"} className="p-1.5 rounded-md text-slate-500 hover:text-amber-700 hover:bg-amber-50">
                                  {u.is_active ? <Ban className="w-3.5 h-3.5" /> : <CheckCircle2 className="w-3.5 h-3.5" />}
                                </button>
                                <button onClick={() => openDelete(u)} title="Excluir" className="p-1.5 rounded-md text-slate-500 hover:text-red-700 hover:bg-red-50">
                                  <Trash2 className="w-3.5 h-3.5" />
                                </button>
                              </div>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>

                  <div className="flex items-center justify-between px-4 py-3 border-t border-slate-100 text-xs text-slate-600">
                    <span>{usersData.total} usuário(s)</span>
                    <div className="flex items-center gap-2">
                      <button
                        disabled={page <= 1}
                        onClick={() => loadUsers(page - 1)}
                        className="px-2.5 py-1 border border-slate-200 rounded-md disabled:opacity-40 hover:bg-slate-50"
                      >
                        Anterior
                      </button>
                      <span>Página {usersData.page} de {usersData.pages}</span>
                      <button
                        disabled={page >= usersData.pages}
                        onClick={() => loadUsers(page + 1)}
                        className="px-2.5 py-1 border border-slate-200 rounded-md disabled:opacity-40 hover:bg-slate-50"
                      >
                        Próxima
                      </button>
                    </div>
                  </div>
                </div>
              </div>
            )}

            {tab === "instances" && (
              <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
                <div className="overflow-x-auto">
                  <table className="w-full text-xs">
                    <thead className="bg-slate-50 text-slate-600 uppercase text-[10px] tracking-wider">
                      <tr>
                        <th className="text-left px-4 py-3">Instância</th>
                        <th className="text-left px-4 py-3">Identificador</th>
                        <th className="text-left px-4 py-3">Proprietário</th>
                        <th className="text-left px-4 py-3">Status</th>
                        <th className="text-left px-4 py-3">Padrão</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {instancesData.items.length === 0 && (
                        <tr>
                          <td colSpan={5} className="text-center py-8 text-slate-500">Nenhuma instância cadastrada.</td>
                        </tr>
                      )}
                      {instancesData.items.map((inst) => (
                        <tr key={inst.id} className="hover:bg-slate-50/60">
                          <td className="px-4 py-3 font-medium text-slate-900">{inst.name}</td>
                          <td className="px-4 py-3 text-slate-600">{inst.instance_name}</td>
                          <td className="px-4 py-3">
                            <div className="text-slate-800">{inst.owner_name}</div>
                            <div className="text-[10px] text-slate-500">{inst.owner_email}</div>
                          </td>
                          <td className="px-4 py-3">
                            <span className="inline-flex px-2 py-0.5 rounded-full text-[10px] font-semibold bg-slate-100 text-slate-700">
                              {inst.status}
                            </span>
                          </td>
                          <td className="px-4 py-3">{inst.is_default ? "Sim" : "—"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </>
        )}
      </main>

      {/* Modals */}
      {modal && (
        <div className="fixed inset-0 z-50 bg-slate-900/40 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl shadow-xl border border-slate-200 w-full max-w-lg max-h-[90vh] overflow-y-auto">
            <div className="flex items-center justify-between px-5 py-4 border-b border-slate-100">
              <h3 className="text-sm font-semibold text-slate-900">
                {modal === "create" && "Cadastrar Usuário"}
                {modal === "edit" && "Editar Usuário"}
                {modal === "limit" && "Limite de Instâncias"}
                {modal === "password" && "Resetar Senha"}
                {modal === "delete" && "Excluir Usuário"}
              </h3>
              <button onClick={() => setModal(null)} className="p-1 text-slate-400 hover:text-slate-700">
                <X className="w-4 h-4" />
              </button>
            </div>

            {(modal === "create" || modal === "edit") && (
              <form onSubmit={submitModal} className="p-5 space-y-3 text-xs">
                <div>
                  <label className="block text-slate-600 mb-1">Nome</label>
                  <input
                    required
                    value={form.full_name}
                    onChange={(e) => setForm({ ...form, full_name: e.target.value })}
                    className="w-full px-3 py-2 border border-slate-200 rounded-lg"
                  />
                </div>
                <div>
                  <label className="block text-slate-600 mb-1">E-mail</label>
                  <input
                    type="email"
                    required
                    value={form.email}
                    onChange={(e) => setForm({ ...form, email: e.target.value })}
                    className="w-full px-3 py-2 border border-slate-200 rounded-lg"
                  />
                </div>
                <div>
                  <label className="block text-slate-600 mb-1">
                    {modal === "edit" ? "Nova senha (deixe em branco para manter)" : "Senha"}
                  </label>
                  <input
                    type="password"
                    required={modal === "create"}
                    value={form.password}
                    onChange={(e) => setForm({ ...form, password: e.target.value })}
                    className="w-full px-3 py-2 border border-slate-200 rounded-lg"
                  />
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="block text-slate-600 mb-1">Plano</label>
                    <select
                      value={form.plan}
                      onChange={(e) => setForm({ ...form, plan: e.target.value })}
                      className="w-full px-3 py-2 border border-slate-200 rounded-lg bg-white capitalize"
                    >
                      {PLANS.map((p) => (
                        <option key={p} value={p}>{p}</option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label className="block text-slate-600 mb-1">Máx. instâncias WhatsApp</label>
                    <input
                      type="number"
                      min={0}
                      value={form.max_instances}
                      onChange={(e) => setForm({ ...form, max_instances: Number(e.target.value) })}
                      className="w-full px-3 py-2 border border-slate-200 rounded-lg"
                    />
                  </div>
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="block text-slate-600 mb-1">Tipo de usuário</label>
                    <select
                      value={form.is_superuser ? "admin" : "user"}
                      onChange={(e) => setForm({ ...form, is_superuser: e.target.value === "admin" })}
                      className="w-full px-3 py-2 border border-slate-200 rounded-lg bg-white"
                    >
                      <option value="user">Usuário</option>
                      <option value="admin">Administrador</option>
                    </select>
                  </div>
                  <div>
                    <label className="block text-slate-600 mb-1">Status</label>
                    <select
                      value={form.is_active ? "ativo" : "inativo"}
                      onChange={(e) => setForm({ ...form, is_active: e.target.value === "ativo" })}
                      className="w-full px-3 py-2 border border-slate-200 rounded-lg bg-white"
                    >
                      <option value="ativo">Ativo</option>
                      <option value="inativo">Inativo</option>
                    </select>
                  </div>
                </div>
                <div>
                  <label className="block text-slate-600 mb-1">Tipo de serviço</label>
                  <select
                    value={form.service_type}
                    onChange={(e) => setForm({ ...form, service_type: e.target.value })}
                    className="w-full px-3 py-2 border border-slate-200 rounded-lg bg-white"
                  >
                    <option value="trafego">Gestão de Tráfego</option>
                    <option value="sites">Venda de Sites</option>
                  </select>
                </div>

                <div className="flex justify-end gap-2 pt-2">
                  <button type="button" onClick={() => setModal(null)} className="px-4 py-2 rounded-lg border border-slate-200 text-slate-700 hover:bg-slate-50">
                    Cancelar
                  </button>
                  <button type="submit" disabled={saving} className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-semibold disabled:opacity-50">
                    {saving ? "Salvando..." : "Salvar"}
                  </button>
                </div>
              </form>
            )}

            {modal === "limit" && (
              <form onSubmit={submitModal} className="p-5 space-y-4 text-xs">
                <p className="text-slate-600">
                  Usuário: <strong>{selectedUser?.full_name}</strong>
                </p>
                <div>
                  <label className="block text-slate-600 mb-1">Quantidade máxima de instâncias</label>
                  <input
                    type="number"
                    min={0}
                    required
                    value={limitValue}
                    onChange={(e) => setLimitValue(Number(e.target.value))}
                    className="w-full px-3 py-2 border border-slate-200 rounded-lg"
                  />
                </div>
                <div className="flex justify-end gap-2">
                  <button type="button" onClick={() => setModal(null)} className="px-4 py-2 rounded-lg border border-slate-200 text-slate-700 hover:bg-slate-50">
                    Cancelar
                  </button>
                  <button type="submit" disabled={saving} className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-semibold disabled:opacity-50">
                    {saving ? "Salvando..." : "Atualizar limite"}
                  </button>
                </div>
              </form>
            )}

            {modal === "password" && (
              <form onSubmit={submitModal} className="p-5 space-y-4 text-xs">
                <p className="text-slate-600">
                  Redefinir senha de <strong>{selectedUser?.full_name}</strong>. Deixe em branco para gerar uma senha temporária.
                </p>
                <div>
                  <label className="block text-slate-600 mb-1">Nova senha (opcional)</label>
                  <input
                    type="password"
                    value={newPassword}
                    onChange={(e) => setNewPassword(e.target.value)}
                    className="w-full px-3 py-2 border border-slate-200 rounded-lg"
                  />
                </div>
                <div className="flex justify-end gap-2">
                  <button type="button" onClick={() => setModal(null)} className="px-4 py-2 rounded-lg border border-slate-200 text-slate-700 hover:bg-slate-50">
                    Cancelar
                  </button>
                  <button type="submit" disabled={saving} className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-semibold disabled:opacity-50">
                    {saving ? "Salvando..." : "Resetar senha"}
                  </button>
                </div>
              </form>
            )}

            {modal === "delete" && (
              <form onSubmit={submitModal} className="p-5 space-y-4 text-xs">
                <p className="text-slate-700">
                  Tem certeza que deseja excluir <strong>{selectedUser?.full_name}</strong>? Todos os dados vinculados
                  (leads, campanhas, conversas, instâncias e configurações) serão removidos.
                </p>
                <div className="flex justify-end gap-2">
                  <button type="button" onClick={() => setModal(null)} className="px-4 py-2 rounded-lg border border-slate-200 text-slate-700 hover:bg-slate-50">
                    Cancelar
                  </button>
                  <button type="submit" disabled={saving} className="px-4 py-2 rounded-lg bg-red-600 hover:bg-red-700 text-white font-semibold disabled:opacity-50">
                    {saving ? "Excluindo..." : "Excluir"}
                  </button>
                </div>
              </form>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

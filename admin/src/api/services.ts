// One function per admin API. Pages import from here only.

import type {
  AdminSession,
  AdminUser,
  BrokerStatus,
  BrokerWithStats,
  EmailSettings,
  EmailSettingsInput,
  TestEmailKind,
  SmsMessage,
  SmsSettings,
  StatusVisibility,
  StatusVisibilityInput,
  LeadRules,
  SalesforceCleanInput,
  SalesforceCredentials,
  SalesforceCredentialsInput,
  SalesforceEnv,
  SalesforceTestResult,
  SalesforceRemoved,
  SalesforceStatus,
  SmsSettingsInput,
  SmsProvider,
  WhatsAppSettings,
  WhatsAppSettingsInput,
  Enquiry,
  EnquiryFilters,
  LeadField,
  AccountField,
  AccountForm,
  LeadForm,
  Overview,
  MediaKind,
  ProjectAccess,
  ProjectMedia,
  ProjectRef,
  ProjectVideo,
  ProjectWithAccess,
  LeadRequest,
  LeadRequestStatus,
  ContentKind,
  ProjectContent,
  SalesManager,
  SalesManagerEdit,
  BrokerProjectChoice,
  ManagerRole,
  BrokerageFilter,
  BrokerageRecord,
  BrokerageSummary,
  BrokerageTerms,
  Withdrawal,
  WithdrawalFilter,
} from '@/types';
import { env, mediaUrl, request, requestFile } from './client';
import { endpoints } from './endpoints';
import * as map from './mappers';
import { mock } from './mock';

type ListResponse = { records: Record<string, any>[] };

/** The backend's role values; sales managers keep the database value they had when they were called HODs. */
const PORTAL_ROLES: Record<string, AdminUser['role']> = { admin: 'admin', head: 'head', hod: 'sales_manager' };

export const authApi = {
  async login(email: string, password: string): Promise<AdminSession> {
    if (env.useMock) return mock.login(email, password);
    const res = await request<{ token: string; user: Record<string, any> }>(endpoints.login(), {
      method: 'POST',
      body: { email: email.trim(), password },
      auth: false,
    });
    return {
      token: res.token,
      user: { id: res.user.Id, name: res.user.Name, email: res.user.Email, role: PORTAL_ROLES[res.user.Role] ?? 'admin' },
    };
  },
  restore(session: AdminSession) {
    if (env.useMock) mock.restore(session);
  },
  /** Your own password (every role); other sessions are signed out. */
  async changePassword(currentPassword: string, newPassword: string): Promise<void> {
    if (env.useMock) return mock.changePassword(currentPassword, newPassword);
    await request(endpoints.changePassword(), { method: 'POST', body: { currentPassword, newPassword } });
  },
  /** Ends the session on the server too. Call before clearing the stored token. */
  logout() {
    if (env.useMock) return mock.logout();
    request(endpoints.logout(), { method: 'POST' }).catch(() => {});
  },
};

export const overviewApi = {
  /** `projects`: only these (none = all the user's). */
  async get(from?: string, projects: string[] = []): Promise<Overview> {
    if (env.useMock) return mock.overview(from, projects);
    return map.overviewFromSf(await request(endpoints.overview(), { query: { from, projects: projects.join(',') || undefined } }));
  },
};

export const brokerApi = {
  /** `from` limits the performance stats to enquiries created on or after that date. */
  /** `projects`: comma-separated project IDs, only brokers with leads in them. */
  /** `deleted`: only brokers who deleted their account in the app. */
  async list(q: { search?: string; status?: BrokerStatus; from?: string; projects?: string; deleted?: boolean } = {}): Promise<BrokerWithStats[]> {
    if (env.useMock) return mock.listBrokers(q);
    const res = await request<ListResponse>(endpoints.listBrokers(), { query: { ...q, deleted: q.deleted ? 'true' : undefined } });
    return res.records.map(map.brokerWithStatsFromSf);
  },
  async get(id: string): Promise<BrokerWithStats> {
    if (env.useMock) return mock.getBroker(id);
    return map.brokerWithStatsFromSf(await request(endpoints.getBroker(id)));
  },
  /** Creates the account in Salesforce. `syncError` is set when Salesforce didn't take it (retry with `sync`). */
  async approve(id: string, projects: BrokerProjectChoice): Promise<{ syncError?: string }> {
    if (env.useMock) return mock.approveBroker(id, projects);
    const res = await request<{ syncError?: string }>(endpoints.approveBroker(id), { method: 'POST', body: projects });
    return { syncError: res.syncError };
  },
  /** An HOD changes only their own projects; the broker's other ones stay. */
  async setProjects(id: string, projects: BrokerProjectChoice): Promise<BrokerProjectChoice> {
    if (env.useMock) return mock.setBrokerProjects(id, projects);
    return request<BrokerProjectChoice>(endpoints.brokerProjects(id), { method: 'PUT', body: projects });
  },
  /** Approved brokers who can't submit leads yet, because they only have a RERA application number. */
  async listReraPending(): Promise<BrokerWithStats[]> {
    if (env.useMock) return mock.listReraPending();
    const res = await request<ListResponse>(endpoints.reraPending());
    return res.records.map(map.brokerWithStatsFromSf);
  },
  /** RERA approved them: with the number recorded they can submit leads. */
  async recordRera(id: string, reraNo: string) {
    if (env.useMock) return mock.recordRera(id, reraNo);
    await request(endpoints.recordRera(id), { method: 'POST', body: { reraNo } });
  },
  async openDocument(id: number): Promise<Blob> {
    if (env.useMock) return new Blob(['Demo document'], { type: 'text/plain' });
    return requestFile(endpoints.document(id));
  },
  /** Admins only: a broker who deleted their account in the app can log in to it again. They're emailed. */
  async restore(id: string) {
    if (env.useMock) return mock.restoreBroker(id);
    await request(endpoints.restoreBroker(id), { method: 'POST' });
  },
  /** Retries creating an approved registration in Salesforce. */
  async sync(id: string) {
    if (env.useMock) return mock.syncBroker(id);
    await request(endpoints.syncBroker(id), { method: 'POST' });
  },
  async reject(id: string, reason: string) {
    if (env.useMock) return mock.rejectBroker(id, reason);
    await request(endpoints.rejectBroker(id), { method: 'POST', body: { reason } });
  },
};

export const enquiryApi = {
  async list(filters: EnquiryFilters = {}): Promise<Enquiry[]> {
    if (env.useMock) return mock.listEnquiries(filters);
    const res = await request<ListResponse>(endpoints.listEnquiries(), { query: { ...filters } });
    return res.records.map(map.enquiryFromSf);
  },
};

export const settingsApi = {
  async getEmail(): Promise<EmailSettings> {
    if (env.useMock) return mock.getEmailSettings();
    return request<EmailSettings>(endpoints.emailSettings());
  },
  async saveEmail(input: EmailSettingsInput): Promise<EmailSettings> {
    if (env.useMock) return mock.saveEmailSettings(input);
    return request<EmailSettings>(endpoints.emailSettings(), { method: 'PUT', body: input });
  },
  async getSms(): Promise<SmsSettings> {
    if (env.useMock) return mock.getSmsSettings();
    return request<SmsSettings>(endpoints.smsSettings());
  },
  /** The latest login and test SMS, newest first. */
  async listSmsMessages(): Promise<SmsMessage[]> {
    if (env.useMock) return mock.listSmsMessages();
    return (await request<{ records: SmsMessage[] }>(endpoints.smsMessages())).records;
  },
  async saveSms(input: SmsSettingsInput): Promise<SmsSettings> {
    if (env.useMock) return mock.saveSmsSettings(input);
    return request<SmsSettings>(endpoints.smsSettings(), { method: 'PUT', body: input });
  },
  /** Sends the login template with a sample code to `mobile` through the saved Gupshup account. */
  /** `reply`: SMSCannon's answer, shown as is (their documentation doesn't describe it). */
  async testSms(mobile: string): Promise<{ sent: boolean; to: string; code: string; provider?: SmsProvider; reply?: string | null }> {
    if (env.useMock) return mock.testSms(mobile);
    return request(endpoints.testSms(), { method: 'POST', body: { mobile } });
  },
  async getStatusVisibility(): Promise<StatusVisibility> {
    if (env.useMock) return mock.getStatusVisibility();
    return request<StatusVisibility>(endpoints.statusVisibility());
  },
  async saveStatusVisibility(input: StatusVisibilityInput): Promise<StatusVisibility> {
    if (env.useMock) return mock.saveStatusVisibility(input);
    return request<StatusVisibility>(endpoints.statusVisibility(), { method: 'PUT', body: input });
  },
  async getLeadRules(): Promise<LeadRules> {
    if (env.useMock) return mock.getLeadRules();
    return request<LeadRules>(endpoints.leadRules());
  },
  async saveLeadRules(blockAfterVisitDays: number): Promise<LeadRules> {
    if (env.useMock) return mock.saveLeadRules(blockAfterVisitDays);
    return request<LeadRules>(endpoints.leadRules(), { method: 'PUT', body: { blockAfterVisitDays } });
  },
  async getSalesforce(): Promise<SalesforceStatus> {
    if (env.useMock) return mock.getSalesforce();
    return request<SalesforceStatus>(endpoints.salesforce());
  },
  async cleanSalesforce(input: SalesforceCleanInput): Promise<{ removed: SalesforceRemoved; status: SalesforceStatus }> {
    if (env.useMock) return mock.cleanSalesforce(input);
    return request(endpoints.salesforceClean(), { method: 'POST', body: input });
  },
  async getSalesforceCredentials(): Promise<SalesforceCredentials> {
    if (env.useMock) return mock.getSalesforceCredentials();
    return request<SalesforceCredentials>(endpoints.salesforceCredentials());
  },
  async saveSalesforceCredentials(which: SalesforceEnv, input: SalesforceCredentialsInput): Promise<SalesforceCredentials> {
    if (env.useMock) return mock.saveSalesforceCredentials(which, input);
    return request<SalesforceCredentials>(endpoints.salesforceCredentialSet(which), { method: 'PUT', body: input });
  },
  async testSalesforceCredentials(which: SalesforceEnv, input: SalesforceCredentialsInput): Promise<SalesforceTestResult> {
    if (env.useMock) return mock.testSalesforceCredentials(which, input);
    return request<SalesforceTestResult>(endpoints.salesforceCredentialTest(which), { method: 'POST', body: input });
  },
  async useSalesforceCredentials(which: SalesforceEnv | null): Promise<SalesforceCredentials> {
    if (env.useMock) return mock.useSalesforceCredentials(which);
    return request<SalesforceCredentials>(endpoints.salesforceUse(), { method: 'PUT', body: { env: which } });
  },
  async confirmSalesforceOrg(): Promise<SalesforceStatus> {
    if (env.useMock) return mock.confirmSalesforceOrg();
    return request<SalesforceStatus>(endpoints.salesforceConfirmOrg(), { method: 'POST' });
  },
  async getWhatsapp(): Promise<WhatsAppSettings> {
    if (env.useMock) return mock.getWhatsappSettings();
    return request<WhatsAppSettings>(endpoints.whatsappSettings());
  },
  async saveWhatsapp(input: WhatsAppSettingsInput): Promise<WhatsAppSettings> {
    if (env.useMock) return mock.saveWhatsappSettings(input);
    return request<WhatsAppSettings>(endpoints.whatsappSettings(), { method: 'PUT', body: input });
  },
  /** Sends the Authentication template with a sample code to `mobile`, even before WhatsApp is switched on. */
  /** The latest login and test WhatsApp messages, newest first. */
  async listWhatsappMessages(): Promise<SmsMessage[]> {
    if (env.useMock) return mock.listWhatsappMessages();
    return (await request<{ records: SmsMessage[] }>(endpoints.whatsappMessages())).records;
  },
  async testWhatsapp(mobile: string): Promise<{ sent: boolean; to: string; code: string }> {
    if (env.useMock) return mock.testWhatsapp(mobile);
    return request(endpoints.testWhatsapp(), { method: 'POST', body: { mobile } });
  },
  async getAccountForm(): Promise<AccountForm> {
    if (env.useMock) return mock.getAccountForm();
    return request<AccountForm>(endpoints.accountForm());
  },
  async saveAccountForm(fields: AccountField[]): Promise<AccountForm> {
    if (env.useMock) return mock.saveAccountForm(fields);
    return request<AccountForm>(endpoints.accountForm(), { method: 'PUT', body: { fields } });
  },
  async resetAccountForm(): Promise<AccountForm> {
    if (env.useMock) return mock.resetAccountForm();
    return request<AccountForm>(endpoints.resetAccountForm(), { method: 'POST' });
  },
  async getLeadForm(): Promise<LeadForm> {
    if (env.useMock) return mock.getLeadForm();
    return request<LeadForm>(endpoints.leadForm());
  },
  async saveLeadForm(fields: LeadField[]): Promise<LeadForm> {
    if (env.useMock) return mock.saveLeadForm(fields);
    return request<LeadForm>(endpoints.leadForm(), { method: 'PUT', body: { fields } });
  },
  async resetLeadForm(): Promise<LeadForm> {
    if (env.useMock) return mock.resetLeadForm();
    return request<LeadForm>(endpoints.resetLeadForm(), { method: 'POST' });
  },
  async listSalesManagers(): Promise<SalesManager[]> {
    if (env.useMock) return mock.listSalesManagers();
    return (await request<{ records: SalesManager[] }>(endpoints.salesManagers())).records;
  },
  /** `password` (optional) lets them sign in to the portal too. */
  async addSalesManager(name: string, email: string, role: ManagerRole, projectIds: string[], password?: string): Promise<SalesManager> {
    if (env.useMock) return mock.addSalesManager(name, email, role, projectIds, password);
    return request<SalesManager>(endpoints.salesManagers(), { method: 'POST', body: { name, email, role, projectIds, password: password || undefined } });
  },
  /** Saves all of it or nothing. A new email, role or password signs them out. */
  async updateSalesManager(id: number, changes: SalesManagerEdit): Promise<SalesManager> {
    if (env.useMock) return mock.updateSalesManager(id, changes);
    return request<SalesManager>(endpoints.salesManager(id), { method: 'PUT', body: changes });
  },
  async removeSalesManager(id: number): Promise<void> {
    if (env.useMock) return mock.removeSalesManager(id);
    await request(endpoints.salesManager(id), { method: 'DELETE' });
  },
  /** Sends a test email, or a sample of a notification, with the account in use; to the signed-in admin unless `to` is given. */
  async testEmail(kind: TestEmailKind, to?: string): Promise<{ sent: boolean; to: string }> {
    if (env.useMock) return mock.testEmail(to);
    return request(endpoints.testEmail(), { method: 'POST', body: { kind, to } });
  },
};

export const projectApi = {
  async list(): Promise<ProjectRef[]> {
    if (env.useMock) return mock.listProjects();
    const res = await request<ListResponse>(endpoints.listProjects());
    return res.records.map((r) => ({ id: r.Id, name: r.Name }));
  },
  /** Projects with who can see them in the broker app. */
  async listWithAccess(): Promise<ProjectWithAccess[]> {
    if (env.useMock) return mock.listProjectsWithAccess();
    const res = await request<ListResponse>(endpoints.listProjects());
    return res.records.map(map.projectWithAccessFromApi);
  },
  async uploadImage(id: string, kind: MediaKind, file: File): Promise<ProjectMedia> {
    if (env.useMock) return mock.uploadProjectImage(id, kind, file);
    const form = new FormData();
    form.append('file', file);
    const res = await request<{ media: Record<string, any> }>(endpoints.projectImage(id, kind), { method: 'PUT', body: form });
    return map.projectMediaFromApi(res.media);
  },
  async removeImage(id: string, kind: MediaKind): Promise<ProjectMedia> {
    if (env.useMock) return mock.removeProjectImage(id, kind);
    const res = await request<{ media: Record<string, any> }>(endpoints.projectImage(id, kind), { method: 'DELETE' });
    return map.projectMediaFromApi(res.media);
  },
  /** Show brokers the documents and files Salesforce holds for the project, or not. */
  async setSalesforceDocs(id: string, show: boolean): Promise<ProjectMedia> {
    if (env.useMock) return mock.setSalesforceDocs(id, show);
    const res = await request<{ media: Record<string, any> }>(endpoints.projectSalesforceDocs(id), { method: 'PUT', body: { show } });
    return map.projectMediaFromApi(res.media);
  },
  async setVideos(id: string, videos: Pick<ProjectVideo, 'id' | 'title' | 'url'>[]): Promise<ProjectMedia> {
    if (env.useMock) return mock.setProjectVideos(id, videos);
    const res = await request<{ media: Record<string, any> }>(endpoints.projectVideos(id), { method: 'PUT', body: { videos } });
    return map.projectMediaFromApi(res.media);
  },
  /** Every broker, to choose who sees a project. Names and contacts only, no figures. */
  async brokerOptions(): Promise<BrokerWithStats[]> {
    if (env.useMock) return mock.listBrokers({});
    const res = await request<ListResponse>(endpoints.brokerOptions());
    return res.records.map(map.brokerWithStatsFromSf);
  },
  /** Applies to bookings from now on. */
  async setBrokerage(id: string, terms: { brokeragePercent?: number; withdrawablePercent?: number }): Promise<BrokerageTerms> {
    if (env.useMock) return mock.setProjectBrokerage(id, terms);
    return request<BrokerageTerms>(endpoints.projectBrokerage(id), { method: 'PUT', body: terms });
  },
  /** Schemes, photos, documents and videos, newest first. */
  async listContent(id: string): Promise<ProjectContent[]> {
    if (env.useMock) return mock.listProjectContent(id);
    const res = await request<{ records: ProjectContent[] }>(endpoints.projectContent(id));
    return res.records.map((c) => ({ ...c, url: mediaUrl(c.url) }));
  },
  async addContent(id: string, item: { kind: ContentKind; title: string; description?: string; validUntil?: string; file?: File }): Promise<void> {
    if (env.useMock) return mock.addProjectContent(id, item);
    const form = new FormData();
    form.append('kind', item.kind);
    form.append('title', item.title);
    form.append('description', item.description ?? '');
    form.append('validUntil', item.validUntil ?? '');
    if (item.file) form.append('file', item.file);
    await request(endpoints.projectContent(id), { method: 'POST', body: form });
  },
  async removeContent(id: string, item: string): Promise<void> {
    if (env.useMock) return mock.removeProjectContent(item);
    await request(endpoints.projectContentItem(id, item), { method: 'DELETE' });
  },
  async setAccess(id: string, access: ProjectAccess): Promise<ProjectAccess> {
    if (env.useMock) return mock.setProjectAccess(id, access);
    const res = await request<{ access: ProjectAccess }>(endpoints.projectAccess(id), { method: 'PUT', body: access });
    return res.access;
  },
};

/** Leads waiting for approval. Approving creates the lead in Salesforce. */
export const leadRequestApi = {
  async list(status: LeadRequestStatus | '' = 'Pending'): Promise<LeadRequest[]> {
    if (env.useMock) return mock.listLeadRequests(status);
    const res = await request<ListResponse>(endpoints.leadRequests(), { query: { status } });
    return res.records.map(map.leadRequestFromApi);
  },
  /**
   * A duplicate is only approved with `acceptDuplicate`. `visitDate` (YYYY-MM-DD): another site visit date to suggest.
   * `rejectOthers`: picked over the customer's other waiting submissions. Returns how many others were rejected.
   */
  async approve(id: string, opts: { acceptDuplicate: boolean; visitDate?: string; rejectOthers?: boolean }): Promise<number> {
    if (env.useMock) return mock.approveLeadRequest(id, opts.acceptDuplicate, !!opts.rejectOthers);
    const res = await request<{ othersRejected: number }>(endpoints.approveLeadRequest(id), {
      method: 'POST',
      body: { ...opts, visitDate: opts.visitDate || null },
    });
    return res.othersRejected;
  },
  /** `keep`: the customer's existing lead stays, so the other waiting submissions are rejected too. */
  async reject(id: string, reason: string, keep?: { leadId?: string | null }): Promise<number> {
    if (env.useMock) return mock.rejectLeadRequest(id, reason, !!keep);
    const res = await request<{ othersRejected: number }>(endpoints.rejectLeadRequest(id), {
      method: 'POST',
      body: { reason, rejectOthers: !!keep, keptLeadId: keep?.leadId ?? null },
    });
    return res.othersRejected;
  },
};

/** Brokerage on bookings, for the user's projects. */
export const brokerageApi = {
  async list(q: { status?: BrokerageFilter; projectId?: string } = {}): Promise<{ summary: BrokerageSummary; records: BrokerageRecord[] }> {
    if (env.useMock) return mock.listBrokerage(q);
    return request(endpoints.brokerage(), { query: { status: q.status === 'all' ? undefined : q.status, projectId: q.projectId || undefined } });
  },
};

/** Brokers' requests to be paid brokerage. Admins, and HODs for their projects. */
export const withdrawalApi = {
  /** `waiting`: requests not decided yet (for the menu badge). */
  async list(status: WithdrawalFilter = 'open'): Promise<{ waiting: number; records: Withdrawal[] }> {
    if (env.useMock) return mock.listWithdrawals(status);
    return request(endpoints.withdrawals(), { query: { status } });
  },
  /** Approves it: the transfer is next. The broker is notified and can no longer cancel it. */
  async acknowledge(id: number): Promise<Withdrawal> {
    if (env.useMock) return mock.acknowledgeWithdrawal(id);
    return request<Withdrawal>(endpoints.acknowledgeWithdrawal(id), { method: 'POST' });
  },
  /** Until it's paid. The broker is notified with the reason, and can ask again. */
  async reject(id: number, reason: string): Promise<Withdrawal> {
    if (env.useMock) return mock.rejectWithdrawal(id, reason);
    return request<Withdrawal>(endpoints.rejectWithdrawal(id), { method: 'POST', body: { reason } });
  },
  /** The money has been transferred. `reference`: the UTR or transfer reference, shown to the broker. */
  async close(id: number, reference?: string): Promise<Withdrawal> {
    if (env.useMock) return mock.closeWithdrawal(id, reference);
    return request<Withdrawal>(endpoints.closeWithdrawal(id), { method: 'POST', body: { reference: reference?.trim() || null } });
  },
  /** `n`: which of the request's bills, from 0. */
  async openBill(id: number, n: number): Promise<Blob> {
    if (env.useMock) return new Blob(['Demo bill'], { type: 'text/plain' });
    return requestFile(endpoints.withdrawalBill(id, n));
  },
};

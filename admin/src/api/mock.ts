// In-memory demo backend, used while VITE_USE_MOCK=true or no API URL is set.
// Generates a deterministic year of enquiries so every screen has realistic data.

import type {
  AdminSession,
  Broker,
  BrokerStats,
  BrokerWithStats,
  EmailSettings,
  EmailSettingsInput,
  SmsMessage,
  SmsSettings,
  SmsSettingsInput,
  StatusVisibility,
  StatusVisibilityInput,
  LeadRules,
  RecordedOrg,
  SalesforceCleanInput,
  SalesforceCredentials,
  SalesforceCredentialsInput,
  SalesforceEnv,
  SalesforceTestResult,
  SalesforceOrg,
  SalesforceRemoved,
  SalesforceStatus,
  WhatsAppSettings,
  WhatsAppSettingsInput,
  Enquiry,
  EnquiryFilters,
  EnquiryStatus,
  LeadField,
  AccountField,
  AccountForm,
  LeadForm,
  Overview,
  MediaKind,
  ProjectAccess,
  ProjectMedia,
  ProjectVideo,
  ProjectRef,
  ProjectWithAccess,
  LeadRequest,
  LeadRequestStatus,
  ContentKind,
  ProjectContent,
  ProjectManager,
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
import { ENQUIRY_STATUSES } from '@/types';
import { countsAsSiteVisit, isOpen } from '@/utils/metrics';

export const MOCK_ADMIN = { email: 'admin@ambujaneotia.com', password: 'Admin@123' };

const delay = (ms = 350) => new Promise((r) => setTimeout(r, ms));
const DAY = 86400000;
const daysAgo = (d: number) => new Date(Date.now() - d * DAY).toISOString();

// Seeded PRNG so the demo data is stable between reloads.
let seed = 20261101;
const rand = () => {
  seed = (seed + 0x6d2b79f5) | 0;
  let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
  t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
  return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
};
const pick = <T,>(xs: readonly T[]): T => xs[Math.floor(rand() * xs.length)]!;

const projects: (ProjectRef & { location: string })[] = [
  { id: 'a0P001', name: 'Utpalaa', location: 'EM Bypass, Kolkata' },
  { id: 'a0P002', name: 'Ambuja Neotia Riverside', location: 'Howrah, West Bengal' },
  { id: 'a0P003', name: 'Neotia Greens', location: 'Rajarhat, New Town' },
  { id: 'a0P004', name: 'Ecostation Residences', location: 'Sector V, Salt Lake' },
];
// Brokerage terms per project (percent). Missing = no rate yet, 90% withdrawable.
const brokerageTerms = new Map<string, { brokeragePercent: number | null; withdrawablePercent: number }>([
  ['a0P001', { brokeragePercent: 2, withdrawablePercent: 90 }],
  ['a0P002', { brokeragePercent: 1.5, withdrawablePercent: 90 }],
]);
const termsOf = (id: string): BrokerageTerms => {
  const t = brokerageTerms.get(id) ?? { brokeragePercent: null, withdrawablePercent: 90 };
  return { ...t, holdPercent: 100 - t.withdrawablePercent, updatedBy: t.brokeragePercent == null ? null : 'Admin', updatedAt: null };
};
// Demo bookings: amount and terms locked when booked.
type MockBooking = { leadId: string; customer: string; projectId: string; partnerId: string; bookedAt: string; amount: number | null; rate: number | null; release: number; releasedBy?: string; releasedAt?: string; cancelledAt?: string };
const mockBookings: MockBooking[] = [
  { leadId: '00QB1', customer: 'Asha Roy', projectId: 'a0P001', partnerId: '001A1', bookedAt: new Date(Date.now() - 12 * 86400000).toISOString(), amount: 12_500_000, rate: 2, release: 90 },
  { leadId: '00QB2', customer: 'Rohan Dutta', projectId: 'a0P002', partnerId: '001A2', bookedAt: new Date(Date.now() - 40 * 86400000).toISOString(), amount: 8_400_000, rate: 1.5, release: 90 },
  { leadId: '00QB3', customer: 'Meera Sen', projectId: 'a0P003', partnerId: '001A1', bookedAt: new Date(Date.now() - 3 * 86400000).toISOString(), amount: 6_000_000, rate: null, release: 90 },
  { leadId: '00QB4', customer: 'Kunal Bose', projectId: 'a0P001', partnerId: '001A3', bookedAt: new Date(Date.now() - 1 * 86400000).toISOString(), amount: null, rate: 2, release: 90 },
];
const paise = (rupees: number) => Math.round(rupees * 100);
function bookingRecord(b: MockBooking): BrokerageRecord {
  const status = b.cancelledAt ? 'cancelled' : b.amount == null ? 'awaiting_amount' : b.rate == null ? 'awaiting_rate' : b.releasedAt ? 'released' : 'on_hold';
  const total = b.amount != null && b.rate != null ? Math.round(paise(b.amount) * b.rate / 100) : 0;
  const first = Math.round((total * b.release) / 100);
  const withdrawable = status === 'cancelled' ? 0 : status === 'released' ? total : first;
  const onHold = status === 'on_hold' ? total - first : 0;
  return {
    leadId: b.leadId,
    opportunityId: null,
    customer: b.customer,
    projectId: b.projectId,
    projectName: projects.find((p) => p.id === b.projectId)?.name,
    partnerId: b.partnerId,
    partnerName: brokers.find((x) => x.id === b.partnerId)?.accountName,
    bookedAt: b.bookedAt,
    bookingAmount: b.amount,
    brokeragePercent: b.rate,
    withdrawablePercent: b.rate == null ? null : b.release,
    status,
    brokerage: b.amount != null && b.rate != null ? total / 100 : null,
    withdrawable: withdrawable / 100,
    onHold: onHold / 100,
    holdReleasedAt: b.releasedAt ?? null,
    holdReleasedBy: b.releasedBy ?? null,
    cancelledAt: b.cancelledAt ?? null,
  };
}
const mockWithdrawals: Withdrawal[] = [
  { id: 1, leadId: '00QB1', customer: 'Asha Roy', projectName: 'Utpalaa', partnerId: '001A1', partnerName: 'ABC Broker', amount: 150_000, note: 'Invoice AB/24-25/017', status: 'requested', bills: ['invoice-017.pdf', 'site-photo.jpg', 'gst-certificate.pdf'], createdAt: new Date(Date.now() - 2 * 86400000).toISOString(), booking: { withdrawable: 225_000, requested: 150_000, paid: 50_000, available: 25_000 } },
  { id: 2, leadId: '00QB2', customer: 'Rohan Dutta', projectName: 'Ambuja Neotia Riverside', partnerId: '001A2', partnerName: 'Skyline Realty', amount: 113_400, status: 'acknowledged', bills: [], createdAt: new Date(Date.now() - 4 * 86400000).toISOString(), acknowledgedAt: new Date(Date.now() - 3 * 86400000).toISOString(), acknowledgedBy: 'Admin', booking: { withdrawable: 113_400, requested: 113_400, paid: 0, available: 0 } },
  { id: 3, partnerId: '001A1', partnerName: 'ABC Broker', amount: 50_000, status: 'paid', bills: ['bill.jpg'], createdAt: new Date(Date.now() - 20 * 86400000).toISOString(), acknowledgedAt: new Date(Date.now() - 19 * 86400000).toISOString(), acknowledgedBy: 'Admin', paidAt: new Date(Date.now() - 18 * 86400000).toISOString(), paidBy: 'Admin', reference: 'UTR4521889', leadId: '00QB1', customer: 'Asha Roy', projectName: 'Utpalaa', booking: { withdrawable: 225_000, requested: 150_000, paid: 50_000, available: 25_000 } },
];
function brokerageSummary(rows: BrokerageRecord[]): BrokerageSummary {
  const live = rows.filter((r) => r.status === 'on_hold' || r.status === 'released');
  const sum = (k: 'brokerage' | 'withdrawable' | 'onHold') => live.reduce((a, r) => a + (r[k] ?? 0), 0);
  return {
    bookings: rows.length,
    totalBrokerage: sum('brokerage'),
    withdrawable: sum('withdrawable'),
    onHold: sum('onHold'),
    pending: rows.filter((r) => r.status === 'awaiting_amount' || r.status === 'awaiting_rate').length,
    cancelled: rows.filter((r) => r.status === 'cancelled').length,
  };
}

// Admin's per-project visibility. Missing = all brokers. Neotia Greens starts limited to two brokers for the demo.
const projectAccess = new Map<string, ProjectAccess>([['a0P003', { restricted: true, brokerIds: ['001A1', '001A2'] }]]);
// Brokers with their own list; the rest see every project open to them.
const brokerProjects = new Map<string, string[]>();
const brokerAccess = (id: string): BrokerProjectChoice => ({
  all: !brokerProjects.has(id),
  projectIds: projects
    .filter((p) => (brokerProjects.get(id)?.includes(p.id) ?? true) && (!projectAccess.get(p.id)?.restricted || projectAccess.get(p.id)!.brokerIds.includes(id)))
    .map((p) => p.id),
});
function giveProjects(id: string, choice: BrokerProjectChoice) {
  if (choice.all) {
    brokerProjects.delete(id);
    return;
  }
  brokerProjects.set(id, [...choice.projectIds]);
  for (const [projectId, a] of projectAccess) {
    const others = a.brokerIds.filter((b) => b !== id);
    if (a.restricted) projectAccess.set(projectId, { ...a, brokerIds: choice.projectIds.includes(projectId) ? [...others, id] : others });
  }
}
// Admin-added media. Uploaded images become blob: URLs in demo mode.
const projectMedia = new Map<string, ProjectMedia>([
  [
    'a0P001',
    {
      showSalesforceDocs: false,
      salesforceDocuments: 3,
      videos: [
        { id: 'v1', title: 'Project walkthrough', url: 'https://www.youtube.com/watch?v=ScMzIvxBSi4', thumbnailUrl: 'https://img.youtube.com/vi/ScMzIvxBSi4/hqdefault.jpg' },
      ],
    },
  ],
]);
const mediaFor = (id: string): ProjectMedia => {
  const m = projectMedia.get(id) ?? { videos: [], showSalesforceDocs: false, salesforceDocuments: 3 };
  return { ...m, videos: m.videos.map((v) => ({ ...v })) };
};
const YT = /(?:youtube\.com\/(?:watch\?v=|shorts\/|embed\/)|youtu\.be\/)([A-Za-z0-9_-]{11})/;

const BROKER_SEED: [string, Broker['status'], string, number][] = [
  ['ABC Broker', 'Active', '9830012345', 1.6],
  ['Skyline Realty', 'Active', '9831198765', 1.3],
  ['Prime Nest Realtors', 'Active', '9836045123', 1.1],
  ['Kolkata Homes Consultancy', 'Active', '9874412390', 0.9],
  ['Urban Key Partners', 'Active', '9903356781', 0.8],
  ['Riverside Property Hub', 'Active', '9748123456', 0.6],
  ['Salt Lake Estates', 'Active', '9831567420', 0.5],
  ['NewTown Realty Point', 'Active', '9007845612', 0.35],
  ['Eastern Bay Associates', 'Inactive', '9433098712', 0.25],
  ['HomeKey Advisors', 'Pending Approval', '9007711223', 0],
  ['Sunrise Homes & Realty', 'Pending Approval', '9875501234', 0],
  ['Gariahat Property Desk', 'Approved', '9836677889', 0],
  ['Bluebrick Realty', 'Rejected', '9123450987', 0],
];

const brokers: Broker[] = BROKER_SEED.map(([name, status, mobile], i) => {
  const code = name.replace(/[^A-Z]/g, '').padEnd(3, 'X').slice(0, 3);
  return {
    id: `001A${i + 1}`,
    accountName: name,
    status,
    cpMobile: mobile,
    countryCode: '+91',
    cpEmail: `contact@${name.toLowerCase().replace(/[^a-z]/g, '')}.in`,
    cpAddress: pick(['Salt Lake Sector V, Kolkata', 'Park Street, Kolkata', 'New Town, Kolkata', 'Howrah, West Bengal']),
    reraNo: `WBRERA/A/KOL/${2021 + (i % 4)}/000${100 + i * 37}`,
    pan: `${code}P${1000 + i * 271}${String.fromCharCode(65 + i)}`,
    gstin: i % 2 && i >= 9 ? undefined : `19${code}P${1000 + i * 271}${String.fromCharCode(65 + i)}1Z5`,
    ownerName: 'Chandan Kokul',
    createdDate: i >= 9 ? daysAgo(13 - i) : daysAgo(400 - i * 20),
    addedInSalesforce: status === 'Active' || status === 'Inactive',
  };
}).map((b) => ({
  ...b,
  documents: [
    { key: 'rera_no', label: 'RERA No', number: b.reraNo, id: 1, filename: 'rera-certificate.pdf' },
    { key: 'pan', label: 'PAN', number: b.pan, id: null },
  ],
  reraPending: false,
  // What the real API returns too: every field by Salesforce API name (the account form decides what's shown).
  raw: {
    Name: b.accountName,
    CP_Mobile__c: b.cpMobile,
    Country_Code__c: b.countryCode,
    CP_Email__c: b.cpEmail,
    CP_Address__c: b.cpAddress,
    RERA_NO__c: b.reraNo,
    PAN__c: b.pan,
    GSTIN__c: b.gstin,
  },
}));

const FIRST = ['Rohit', 'Priya', 'Anil', 'Sneha', 'Vikram', 'Meera', 'Arjun', 'Kavita', 'Sourav', 'Riya', 'Amit', 'Pooja', 'Debashis', 'Ananya', 'Rahul', 'Ishita'];
const LAST = ['Sharma', 'Sen', 'Gupta', 'Das', 'Roy', 'Bose', 'Banerjee', 'Ghosh', 'Mukherjee', 'Agarwal', 'Chatterjee', 'Jain'];
const CONFIGS = ['2 BHK', '3 BHK', '4 BHK', 'Penthouse'];
const BUDGETS = ['₹75 L – ₹1 Cr', '₹1 Cr – ₹1.5 Cr', '₹1.5 Cr – ₹2 Cr', '₹2 Cr – ₹3 Cr', 'Above ₹3 Cr'];

/** Older enquiries are further along the funnel. */
function statusForAge(age: number): EnquiryStatus {
  const r = rand();
  if (age < 10) return r < 0.5 ? 'New' : r < 0.8 ? 'Working' : 'Follow up';
  if (age < 45) {
    const bands: [number, EnquiryStatus][] = [
      [0.12, 'New'], [0.3, 'Working'], [0.45, 'Follow up'], [0.55, 'Unanswered'], [0.62, 'Not Reachable'],
      [0.72, 'Nurturing'], [0.85, 'Visit confirmed'], [0.93, 'Qualified'], [0.97, 'Unqualified'],
    ];
    return bands.find(([limit]) => r < limit)?.[1] ?? 'DND';
  }
  return r < 0.1 ? 'Nurturing' : r < 0.25 ? 'Visit confirmed' : r < 0.55 ? 'Qualified' : r < 0.8 ? 'Unqualified' : r < 0.9 ? 'No action needed' : 'DND';
}

const enquiries: Enquiry[] = [];
let enquirySeq = 1;
BROKER_SEED.forEach(([, , , weight], bi) => {
  const b = brokers[bi]!;
  const count = Math.round(weight * 22);
  for (let k = 0; k < count; k++) {
    const age = Math.floor(rand() * rand() * 360);
    const project = pick(projects);
    enquiries.push({
      id: `00Q${String(enquirySeq).padStart(5, '0')}`,
      enquiryNumber: `LEAD-${1000 + enquirySeq++}`,
      firstName: pick(FIRST),
      lastName: pick(LAST),
      mobile: `9${Math.floor(100000000 + rand() * 899999999)}`,
      projectId: project.id,
      projectName: project.name,
      configuration: pick(CONFIGS),
      budget: pick(BUDGETS),
      brokerId: b.id,
      brokerName: b.accountName,
      status: statusForAge(age),
      createdDate: daysAgo(age + rand()),
      lastModifiedDate: daysAgo(Math.max(0, age - 3)),
    });
  }
});
enquiries.sort((a, b) => b.createdDate.localeCompare(a.createdDate));

let session: AdminSession | undefined;
const MOCK_TOKEN = 'mock-admin-token';

function requireAdmin() {
  if (!session) throw new Error('Session expired. Please log in again.');
}

const inRange = (iso: string, from?: string, to?: string) => {
  const day = iso.slice(0, 10);
  return (!from || day >= from) && (!to || day <= to);
};

function statsFor(list: Enquiry[]): BrokerStats {
  return {
    enquiries: list.length,
    open: list.filter((e) => isOpen(e.status)).length,
    siteVisits: list.filter((e) => countsAsSiteVisit(e.status)).length,
    // Demo data has no visit dates: confirmed = Visit confirmed, done = Qualified.
    visitsConfirmed: list.filter((e) => e.status === 'Visit confirmed').length,
    visitsDone: list.filter((e) => e.status === 'Qualified').length,
    bookings: list.filter((e) => e.status === 'Qualified').length,
    // Demo data has no Opportunity stages: about half the qualified leads count as booked.
    booked: list.filter((e, i) => e.status === 'Qualified' && i % 2 === 0).length,
    lost: list.filter((e) => e.status === 'Unqualified' || e.status === 'DND' || e.status === 'No action needed').length,
    lastEnquiryDate: list[0]?.createdDate,
  };
}

/** Brokers who deleted their account in the app, and when. */
const deletedBrokers = new Map<string, string>([['001A4', new Date(Date.now() - 3 * 86400000).toISOString()]]);

function brokersWithStats(from?: string, chosen: string[] = []): BrokerWithStats[] {
  const scoped = enquiries.filter((e) => inRange(e.createdDate, from) && (!chosen.length || chosen.includes(e.projectId)));
  return brokers.map((b) => ({ ...b, deletedAt: deletedBrokers.get(b.id), stats: statsFor(scoped.filter((e) => e.brokerId === b.id)) }));
}

function monthKeys(from?: string): string[] {
  const now = new Date();
  const start = from ? new Date(from) : new Date(enquiries.at(-1)?.createdDate ?? now);
  const keys: string[] = [];
  for (let d = new Date(start.getFullYear(), start.getMonth(), 1); d <= now; d.setMonth(d.getMonth() + 1)) {
    keys.push(`${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`);
  }
  return keys;
}

const PRESET_HOSTS: Record<string, [string, number, 'starttls' | 'ssl' | 'none']> = {
  google: ['smtp.gmail.com', 587, 'starttls'],
  microsoft: ['smtp.office365.com', 587, 'starttls'],
};
const leadField = (
  key: string,
  label: string,
  sfField: string,
  type: LeadField['type'],
  required = false,
  options: string[] = [],
  enabled = true,
): Omit<LeadField, 'endpointKey'> => ({
  key,
  label,
  sfField,
  type,
  required,
  enabled,
  core: ['first_name', 'last_name', 'mobile', 'email', 'project', 'site_visit_date', 'address'].includes(key),
  options,
});
/** Same defaults as the backend's app/lead_form.py (Salesforce's leads endpoint keys, 7 Nov 2026). */
const ENDPOINT_KEYS: Record<string, string> = {
  first_name: 'firstName',
  last_name: 'lastName',
  mobile: 'mobile',
  email: 'email',
  project: 'projectId',
  salutation: 'salutation',
  middle_name: 'middleName',
  alternate_mobile: 'alternateMobile',
  alternate_email: 'alternateEmail',
  city: 'permanentAddressCity',
  budget: 'budget',
};
const defaultLeadFields = (): LeadField[] =>
  [
    leadField('first_name', 'First name', 'FirstName', 'text', true),
    leadField('last_name', 'Last name', 'LastName', 'text', true),
    leadField('mobile', 'Mobile', 'MobilePhone', 'phone', true),
    leadField('email', 'Email', 'Email', 'email'),
    leadField('project', 'Project', 'Project__c', 'project', true),
    leadField('site_visit_date', 'Site visit date', 'Preferred_Site_Visit_Date__c', 'date', true),
    leadField('address', 'Customer address', 'Street', 'textarea'),
    // Accepted by Salesforce's endpoint, hidden until an admin switches them on.
    leadField('salutation', 'Salutation', 'Salutation', 'picklist', false, ['Mr.', 'Ms.', 'Mrs.', 'Dr.'], false),
    leadField('middle_name', 'Middle name', 'MiddleName', 'text', false, [], false),
    leadField('alternate_mobile', 'Alternate mobile', 'Alternate_Mobile_No__c', 'phone', false, [], false),
    leadField('alternate_email', 'Alternate email', 'RDS_Alternate_Email_Id__c', 'email', false, [], false),
    leadField('city', 'City', 'Permanent_Address_City__c', 'text', false, [], false),
    leadField('budget', 'Budget', 'Budget_In_Lacs__c', 'picklist', false, ['Rs 1 Cr to 2 Cr'], false),
    // Not accepted by Salesforce's endpoint yet.
    leadField('configuration', 'Configuration', 'Configuration__c', 'picklist', false, ['1 BHK', '2 BHK', '3 BHK', '4 BHK', 'Penthouse'], false),
    leadField('remarks', 'Remarks', 'Description', 'textarea', false, [], false),
  ].map((f) => ({ ...f, endpointKey: ENDPOINT_KEYS[f.key] ?? '' }));
const ALWAYS_REQUIRED = ['first_name', 'last_name', 'mobile', 'project'];
let leadForm: LeadForm = { fields: defaultLeadFields(), alwaysRequired: ALWAYS_REQUIRED, customized: false };

const accountField = (
  key: string,
  label: string,
  sfField: string,
  endpointKey: string,
  type: AccountField['type'],
  section: AccountField['section'],
  extra: Partial<AccountField> = {},
): AccountField => ({ key, label, sfField, endpointKey, type, section, required: false, enabled: true, core: false, options: [], ...extra });

/** Same defaults as the backend's app/account_form.py. */
const defaultAccountFields = (): AccountField[] => [
  accountField('account_name', 'Firm / Account Name', 'Name', 'accountName', 'text', 'business', { required: true, core: true }),
  accountField('rera_no', 'RERA No', 'RERA_NO__c', 'reraNo', 'text', 'business', { required: true }),
  accountField('rera_application_no', 'RERA Application No', 'RERA_Application_No__c', '', 'text', 'business'),
  accountField('pan', 'PAN', 'PAN__c', 'pan', 'pan', 'business', { required: true }),
  accountField('gstin', 'GSTIN', 'GSTIN__c', 'gstin', 'gstin', 'business'),
  accountField('website', 'Website', 'Website', '', 'url', 'business'),
  accountField('country_code', 'Country Code', 'Country_Code__c', 'countryCode', 'picklist', 'contact', { options: ['+91'], defaultValue: '+91' }),
  accountField('mobile', 'CP Mobile', 'CP_Mobile__c', 'cpMobile', 'mobile', 'contact', { required: true, core: true }),
  accountField('email', 'CP Email (used to log in)', 'CP_Email__c', 'cpEmail', 'email', 'contact', { required: true, core: true }),
  accountField('phone', 'Phone', 'Phone', 'phone', 'tel', 'contact'),
  accountField('cp_address', 'CP Address', 'CP_Address__c', 'cpAddress', 'textarea', 'contact'),
  accountField('description', 'Description', 'Description', '', 'textarea', 'contact', { enabled: false }),
];
const ACCOUNT_SECTIONS = { business: 'Business', contact: 'Contact' } as const;
const CORE_ACCOUNT_KEYS = ['account_name', 'email', 'mobile'];
let accountForm: AccountForm = { fields: defaultAccountFields(), coreKeys: CORE_ACCOUNT_KEYS, sections: ACCOUNT_SECTIONS, customized: false };

let managers: SalesManager[] = [];
let nextManagerId = 1;
let projectContent: (ProjectContent & { projectId: string })[] = [];
const managersOf = (projectId: string): ProjectManager[] =>
  managers.filter((m) => m.projectIds.includes(projectId)).map(({ id, name, email, role }) => ({ id, name, email, role }));
let emailSettings: EmailSettings = { source: 'none', configured: false, hasPassword: false };
const LEAD_STATUSES = ['New', 'Working', 'Follow up', 'Unanswered', 'Not Reachable', 'Nurturing', 'Visit confirmed', 'Qualified', 'Unqualified', 'DND', 'No action needed'];
const OPPORTUNITY_STAGES = ['Qualification', 'Needs Analysis', 'Leased', 'Open', 'Proposal', 'Negotiation', 'Site Visit', 'Visit Confirmed', 'Visit Done', 'Revisit', 'Booked', 'Blocked', 'Booking Cancelled', 'Closed Lost', 'Closed Won'];
let hiddenFromBrokers: StatusVisibilityInput = { hiddenStatuses: [], hiddenStages: [] };
let statusesUpdated: { at?: string; by?: string } = {};
const statusView = (): StatusVisibility => ({
  leadStatuses: LEAD_STATUSES.map((value) => ({ value, visible: !hiddenFromBrokers.hiddenStatuses.includes(value) })),
  opportunityStages: OPPORTUNITY_STAGES.map((value) => ({ value, visible: !hiddenFromBrokers.hiddenStages.includes(value) })),
  updatedAt: statusesUpdated.at,
  updatedBy: statusesUpdated.by,
});

/** As the server does: reviewers see 98XXXXXX45, and a key to group one customer's leads. */
const maskMobile = (m: string) => {
  const d = m.replace(/\D/g, '').slice(-10);
  return d.length < 6 ? 'X'.repeat(d.length) : `${d.slice(0, 2)}${'X'.repeat(d.length - 4)}${d.slice(-2)}`;
};
function masked<T extends { mobile: string; customerKey?: string }>(r: T): T {
  return { ...r, mobile: maskMobile(r.mobile), customerKey: r.mobile.replace(/\D/g, '').slice(-10) };
}

let leadRules: LeadRules = { blockAfterVisitDays: 30 };

// Settings -> Salesforce: production connected, with a broker and a project left over from the test sandbox.
const sfOrg: SalesforceOrg = { orgId: '00D5j000000AbCdEAK', instanceUrl: 'https://ambujaneotia.my.salesforce.com', loginUrl: 'https://login.salesforce.com', sandbox: false };
let sfRecorded: RecordedOrg | null = null;
let sfOld = {
  brokers: [{ id: '001C6000014TestAAA', name: 'Sandbox Test Broker', mobile: '9000000001', leads: 4 }],
  projects: [{ id: 'a0LC6000001TestAAA', name: 'Test Project (sandbox)', leads: 2, hasSetup: true }],
};
let sfTotals = { leads: 9, leadRequests: 2, bookings: 1, withdrawals: 1 };

let sfCredentials: SalesforceCredentials = {
  active: 'production',
  sets: {
    production: {
      saved: true,
      loginUrl: 'https://login.salesforce.com',
      clientId: '3MVG9prodClientId',
      partnerRecordTypeId: '',
      partnerOwnerId: '',
      hasClientSecret: true,
      hasWebhookSecret: true,
      updatedAt: new Date(Date.now() - 86400000).toISOString(),
      updatedBy: 'Portal Admin',
    },
    sandbox: { saved: false, loginUrl: 'https://test.salesforce.com' },
  },
};

function salesforceView(): SalesforceStatus {
  const none = { leads: 0, leadRequests: 0, bookings: 0, withdrawals: 0 };
  return {
    mode: 'live',
    connected: true,
    org: sfOrg,
    recordedOrg: sfRecorded,
    orgChanged: false,
    totals: { ...sfTotals },
    brokersInDatabase: 6 + sfOld.brokers.length,
    salesforce: { brokers: 6, projects: 3 },
    notInOrg: {
      brokers: { count: sfOld.brokers.length, items: sfOld.brokers, activity: sfOld.brokers.length ? { leads: 4, leadRequests: 1, bookings: 1, withdrawals: 1 } : none },
      projects: { count: sfOld.projects.length, items: sfOld.projects, activity: sfOld.projects.length ? { ...none, leads: 2 } : none },
    },
  };
}

let whatsappSettings: WhatsAppSettings = {
  enabled: false,
  active: false,
  method: 'password',
  hasApiKey: false,
  hasPassword: false,
  codeInButton: true,
  autoOptIn: false,
  body: '*{code}* is your verification code. For your security, do not share this code.',
  footer: '',
  deliveryReportUrl: 'https://neocp.ambujaneotia.com/api/webhooks/gupshup/whatsapp/3f9c2a…',
};
let smsMessages: SmsMessage[] = [];
let whatsappMessages: SmsMessage[] = [];
const DEMO_REPORT_URL = 'https://api.example.com/webhooks/gupshup/sms/demo';
let smsSettings: SmsSettings = {
  deliveryReportUrl: DEMO_REPORT_URL,
  source: 'none',
  configured: false,
  hasPassword: false,
  template:
    '{code} is your OTP to log in to the Ambuja Neotia Partners app. It is valid for 5 minutes. Do not share it with anyone. - Ambuja Neotia',
};

export const mock = {
  async login(email: string, password: string): Promise<AdminSession> {
    await delay(600);
    if (email.trim().toLowerCase() !== MOCK_ADMIN.email || password !== MOCK_ADMIN.password) {
      throw new Error('Incorrect email or password.');
    }
    session = { token: MOCK_TOKEN, user: { id: '005A1', name: 'Portal Admin', email: MOCK_ADMIN.email, role: 'admin' } };
    return session;
  },
  restore(s: AdminSession) {
    session = s.token === MOCK_TOKEN ? s : undefined;
  },
  async changePassword(currentPassword: string, newPassword: string) {
    await delay(400);
    requireAdmin();
    if (currentPassword !== MOCK_ADMIN.password) throw new Error('Your current password is incorrect.');
    if (newPassword.length < 8) throw new Error('Use at least 8 characters.');
  },
  logout() {
    session = undefined;
  },

  async overview(from?: string, chosen: string[] = []): Promise<Overview> {
    await delay();
    requireAdmin();
    const inScope = (projectId: string) => !chosen.length || chosen.includes(projectId);
    const scoped = enquiries.filter((e) => inRange(e.createdDate, from) && inScope(e.projectId));
    const totals = statsFor(scoped);
    const ranked = brokersWithStats(from, chosen)
      .filter((b) => b.stats.enquiries > 0)
      .sort((a, b) => b.stats.bookings - a.stats.bookings || b.stats.enquiries - a.stats.enquiries);
    return {
      enquiriesConnected: true,
      activeBrokers: chosen.length ? ranked.filter((b) => b.status === 'Active').length : brokers.filter((b) => b.status === 'Active').length,
      pendingApprovals: brokers.filter((b) => b.status === 'Pending Approval').length,
      enquiries: totals.enquiries,
      siteVisits: totals.siteVisits,
      visitsConfirmed: totals.visitsConfirmed,
      visitsDone: totals.visitsDone,
      bookings: totals.bookings,
      booked: totals.booked,
      pipeline: ENQUIRY_STATUSES.map((status) => ({ status, count: scoped.filter((e) => e.status === status).length })),
      monthly: monthKeys(from).map((month) => {
        const inMonth = scoped.filter((e) => e.createdDate.startsWith(month));
        const qualified = inMonth.filter((e) => e.status === 'Qualified').length;
        return { month, enquiries: inMonth.length, bookings: qualified, booked: Math.round(qualified / 2) };
      }),
      topBrokers: ranked.slice(0, 5),
      byProject: projects
        .filter((p) => inScope(p.id))
        .map((p) => {
          const s = statsFor(scoped.filter((e) => e.projectId === p.id));
          return { projectId: p.id, projectName: p.name, enquiries: s.enquiries, siteVisits: s.siteVisits, bookings: s.bookings, booked: s.booked };
        })
        .sort((a, b) => b.enquiries - a.enquiries),
    };
  },

  async listBrokers(q: { search?: string; status?: string; from?: string; projects?: string; deleted?: boolean }): Promise<BrokerWithStats[]> {
    await delay();
    requireAdmin();
    const needle = q.search?.trim().toLowerCase();
    const chosen = q.projects ? q.projects.split(',') : [];
    return brokersWithStats(q.from, chosen).filter(
      (b) =>
        (!chosen.length || b.stats.enquiries > 0) &&
        (!q.status || b.status === q.status) &&
        (!q.deleted || !!b.deletedAt) &&
        (!needle || [b.accountName, b.cpMobile, b.cpEmail, b.reraNo].some((f) => f.toLowerCase().includes(needle))),
    );
  },

  async getBroker(id: string): Promise<BrokerWithStats> {
    await delay(250);
    requireAdmin();
    const b = brokersWithStats().find((x) => x.id === id);
    if (!b) throw new Error('Broker not found');
    return { ...b, projectAccess: brokerAccess(id) };
  },

  async restoreBroker(id: string) {
    await delay(300);
    requireAdmin();
    if (!deletedBrokers.delete(id)) throw new Error("This account isn't deleted.");
  },

  async setBrokerProjects(id: string, choice: BrokerProjectChoice): Promise<BrokerProjectChoice> {
    await delay(300);
    requireAdmin();
    giveProjects(id, choice);
    return brokerAccess(id);
  },

  async approveBroker(id: string, choice: BrokerProjectChoice): Promise<{ syncError?: string }> {
    await delay(500);
    requireAdmin();
    const b = brokers.find((x) => x.id === id);
    if (!b || b.status !== 'Pending Approval') throw new Error('This registration is no longer pending.');
    giveProjects(id, choice);
    // Approval creates the account in Salesforce, already approved: the broker can log in.
    b.status = 'Active';
    b.addedInSalesforce = true;
    return {};
  },

  async listReraPending(): Promise<BrokerWithStats[]> {
    await delay(250);
    requireAdmin();
    return brokersWithStats().filter((b) => b.reraPending);
  },

  async recordRera(id: string, reraNo: string) {
    await delay(400);
    requireAdmin();
    const b = brokers.find((x) => x.id === id);
    if (!b?.reraPending) throw new Error("This broker isn't waiting for a RERA number.");
    b.reraPending = false;
    b.reraNo = reraNo;
  },

  async syncBroker(id: string) {
    await delay(500);
    requireAdmin();
    const b = brokers.find((x) => x.id === id);
    if (!b || b.status !== 'Approved') throw new Error("This registration doesn't need syncing.");
    b.status = 'Active';
    b.addedInSalesforce = true;
    b.syncError = undefined;
  },

  async rejectBroker(id: string, reason: string) {
    await delay(500);
    requireAdmin();
    const b = brokers.find((x) => x.id === id);
    if (!b || b.status !== 'Pending Approval') throw new Error('This registration is no longer pending.');
    b.status = 'Rejected';
    void reason;
  },

  async listEnquiries(f: EnquiryFilters): Promise<Enquiry[]> {
    await delay();
    requireAdmin();
    const needle = f.search?.trim().toLowerCase();
    return enquiries.filter(
      (e) =>
        (!f.status || e.status === f.status) &&
        // Demo data has no visit dates or Opportunity stages: the same stand-ins as the Overview figures.
        (!f.stage ||
          (f.stage === 'visit_confirmed' && e.status === 'Visit confirmed') ||
          (f.stage === 'visit_done' && e.status === 'Qualified') ||
          (f.stage === 'booked' && e.status === 'Qualified' && Number(e.id.slice(-1)) % 2 === 0)) &&
        (!f.brokerId || e.brokerId === f.brokerId) &&
        (!f.projectId || e.projectId === f.projectId) &&
        (!f.projects || f.projects.split(',').includes(e.projectId)) &&
        inRange(e.createdDate, f.from, f.to) &&
        (!needle ||
          [`${e.firstName} ${e.lastName}`, e.mobile, e.enquiryNumber ?? '', e.brokerName ?? ''].some((x) =>
            x.toLowerCase().includes(needle),
          )),
    ).map(masked);
  },

  async getEmailSettings(): Promise<EmailSettings> {
    await delay(200);
    requireAdmin();
    return { ...emailSettings };
  },

  async saveEmailSettings(input: EmailSettingsInput): Promise<EmailSettings> {
    await delay(500);
    requireAdmin();
    if (!input.appPassword?.replace(/\s/g, '') && !emailSettings.hasPassword) throw new Error('Enter the app password.');
    const [host, port, security] = PRESET_HOSTS[input.provider] ?? [input.host ?? '', input.port ?? 587, input.security ?? 'starttls'];
    emailSettings = {
      source: 'admin',
      configured: true,
      provider: input.provider,
      email: input.email.toLowerCase(),
      host,
      port,
      security,
      fromName: input.fromName,
      hasPassword: true,
      updatedAt: new Date().toISOString(),
      updatedBy: session?.user.name,
    };
    return { ...emailSettings };
  },

  async getSmsSettings(): Promise<SmsSettings> {
    await delay(200);
    requireAdmin();
    return { ...smsSettings };
  },

  async saveSmsSettings(input: SmsSettingsInput): Promise<SmsSettings> {
    await delay(500);
    requireAdmin();
    const cannon = input.provider === 'smscannon';
    if (cannon && !input.apiKey?.trim() && !smsSettings.hasApiKey) throw new Error('Enter the SMSCannon API key.');
    if (!cannon && !input.password?.trim() && !smsSettings.hasPassword) throw new Error('Enter the Gupshup password.');
    const template = input.template.trim().replace('{#var#}', '{code}');
    if (template.split('{code}').length !== 2) throw new Error('template: Template must contain the code placeholder exactly once: {#var#} or {code}');
    smsSettings = {
      source: 'admin',
      configured: true,
      deliveryReportUrl: DEMO_REPORT_URL,
      provider: input.provider,
      userid: input.userid.trim() || smsSettings.userid,
      senderId: input.senderId.trim().toUpperCase(),
      entityId: input.entityId.trim(),
      templateId: input.templateId.trim(),
      template,
      hasPassword: smsSettings.hasPassword || !!input.password?.trim(),
      hasApiKey: smsSettings.hasApiKey || !!input.apiKey?.trim(),
      ready: true,
      updatedAt: new Date().toISOString(),
      updatedBy: session?.user.name,
    };
    return { ...smsSettings };
  },

  async testSms(mobile: string) {
    await delay(800);
    requireAdmin();
    if (!smsSettings.ready) throw new Error('Save the SMS account first.');
    const to = `******${mobile.replace(/\D/g, '').slice(-4)}`;
    smsMessages = [{ id: Date.now(), to, purpose: 'test', status: 'accepted', sentAt: new Date().toISOString() }, ...smsMessages];
    const cannon = smsSettings.provider === 'smscannon';
    return { sent: true, to: `+91 ${to}`, code: '482913', provider: smsSettings.provider, reply: cannon ? '{"status":"success","msgid":"DEMO123"}' : null };
  },

  async listWhatsappMessages(): Promise<SmsMessage[]> {
    await delay();
    return whatsappMessages.slice(0, 10);
  },
  async listSmsMessages(): Promise<SmsMessage[]> {
    await delay(150);
    requireAdmin();
    return smsMessages.slice(0, 10);
  },

  async getStatusVisibility(): Promise<StatusVisibility> {
    await delay(200);
    requireAdmin();
    return statusView();
  },

  async saveStatusVisibility(input: StatusVisibilityInput): Promise<StatusVisibility> {
    await delay(400);
    requireAdmin();
    hiddenFromBrokers = { hiddenStatuses: [...input.hiddenStatuses], hiddenStages: [...input.hiddenStages] };
    statusesUpdated = { at: new Date().toISOString(), by: session?.user.name };
    return statusView();
  },

  async getLeadRules(): Promise<LeadRules> {
    await delay(200);
    requireAdmin();
    return { ...leadRules };
  },

  async saveLeadRules(blockAfterVisitDays: number): Promise<LeadRules> {
    await delay(400);
    requireAdmin();
    leadRules = { blockAfterVisitDays, updatedAt: new Date().toISOString(), updatedBy: session?.user.name };
    return { ...leadRules };
  },

  async getSalesforce(): Promise<SalesforceStatus> {
    await delay(300);
    requireAdmin();
    return salesforceView();
  },

  async cleanSalesforce(input: SalesforceCleanInput): Promise<{ removed: SalesforceRemoved; status: SalesforceStatus }> {
    await delay(600);
    requireAdmin();
    if (input.confirm.trim().toUpperCase() !== 'DELETE') throw new Error('Type DELETE to confirm.');
    const before = salesforceView().notInOrg!;
    const removed: SalesforceRemoved = { brokers: 0, projects: 0, leads: 0, leadRequests: 0, bookings: 0, withdrawals: 0 };
    if (input.brokers) {
      removed.brokers = before.brokers!.count;
      for (const k of ['leads', 'leadRequests', 'bookings', 'withdrawals'] as const) removed[k] += before.brokers!.activity[k];
      sfOld = { ...sfOld, brokers: [] };
    }
    if (input.projects) {
      removed.projects = before.projects!.count;
      removed.leads += before.projects!.activity.leads;
      sfOld = { ...sfOld, projects: [] };
    }
    for (const k of ['leads', 'leadRequests', 'bookings', 'withdrawals'] as const) sfTotals[k] = Math.max(0, sfTotals[k] - removed[k]);
    if (input.allActivity) {
      for (const k of ['leads', 'leadRequests', 'bookings', 'withdrawals'] as const) removed[k] += sfTotals[k];
      sfTotals = { leads: 0, leadRequests: 0, bookings: 0, withdrawals: 0 };
    }
    sfRecorded = { orgId: sfOrg.orgId, instanceUrl: sfOrg.instanceUrl, sandbox: false, since: new Date().toISOString(), by: session?.user.name };
    return { removed, status: salesforceView() };
  },

  async getSalesforceCredentials(): Promise<SalesforceCredentials> {
    await delay(200);
    requireAdmin();
    return structuredClone(sfCredentials);
  },

  async saveSalesforceCredentials(which: SalesforceEnv, input: SalesforceCredentialsInput): Promise<SalesforceCredentials> {
    await delay(400);
    requireAdmin();
    const before = sfCredentials.sets[which];
    if (!input.clientId.trim()) throw new Error('Enter the client ID.');
    if (!input.clientSecret && !before.hasClientSecret) throw new Error('Enter the client secret.');
    sfCredentials.sets[which] = {
      saved: true,
      loginUrl: input.loginUrl || before.loginUrl,
      clientId: input.clientId,
      partnerRecordTypeId: input.partnerRecordTypeId,
      partnerOwnerId: input.partnerOwnerId,
      hasClientSecret: true,
      hasWebhookSecret: !!input.webhookSecret || !!before.hasWebhookSecret,
      updatedAt: new Date().toISOString(),
      updatedBy: session?.user.name,
    };
    return structuredClone(sfCredentials);
  },

  async testSalesforceCredentials(which: SalesforceEnv, input: SalesforceCredentialsInput): Promise<SalesforceTestResult> {
    await delay(600);
    requireAdmin();
    const sandbox = (input.loginUrl || sfCredentials.sets[which].loginUrl).includes('test.salesforce.com');
    return {
      orgId: sandbox ? '00DC6000000SbxAAA' : '00D5j000000AbCdEAK',
      instanceUrl: sandbox ? 'https://ambujaneotia--amnpartial.sandbox.my.salesforce.com' : 'https://ambujaneotia.my.salesforce.com',
      loginUrl: input.loginUrl,
      sandbox,
      ...(sandbox !== (which === 'sandbox') ? { warning: `These details reach a ${sandbox ? 'sandbox' : 'production org'}.` } : {}),
    };
  },

  async useSalesforceCredentials(which: SalesforceEnv | null): Promise<SalesforceCredentials> {
    await delay(500);
    requireAdmin();
    if (which && !sfCredentials.sets[which].saved) throw new Error('Save these credentials first.');
    sfCredentials = { ...sfCredentials, active: which, changedAt: new Date().toISOString(), changedBy: session?.user.name };
    return structuredClone(sfCredentials);
  },

  async confirmSalesforceOrg(): Promise<SalesforceStatus> {
    await delay(300);
    requireAdmin();
    sfRecorded = { orgId: sfOrg.orgId, instanceUrl: sfOrg.instanceUrl, sandbox: false, since: new Date().toISOString(), by: session?.user.name };
    return salesforceView();
  },

  async getWhatsappSettings(): Promise<WhatsAppSettings> {
    await delay(200);
    requireAdmin();
    return { ...whatsappSettings };
  },

  async saveWhatsappSettings(input: WhatsAppSettingsInput): Promise<WhatsAppSettings> {
    await delay(500);
    requireAdmin();
    const usesPassword = input.method === 'password';
    if (!usesPassword && !input.apiKey?.trim() && !whatsappSettings.hasApiKey) throw new Error('Enter the Gupshup API key.');
    if (usesPassword && !input.password?.trim() && !whatsappSettings.hasPassword) throw new Error('Enter the password of this Gupshup WhatsApp account.');
    let source = input.source.replace(/\D/g, '');
    if (source.length === 10) source = `91${source}`;
    whatsappSettings = {
      ...whatsappSettings,
      enabled: input.enabled,
      active: input.enabled,
      source,
      appName: input.appName.trim(),
      templateId: input.templateId.trim(),
      codeInButton: input.codeInButton,
      method: input.method,
      userid: input.userid,
      body: input.body.replace('{{1}}', '{code}'),
      footer: input.footer,
      autoOptIn: input.autoOptIn,
      hasApiKey: whatsappSettings.hasApiKey || !!input.apiKey?.trim(),
      hasPassword: whatsappSettings.hasPassword || !!input.password?.trim(),
      updatedAt: new Date().toISOString(),
      updatedBy: session?.user.name,
    };
    return { ...whatsappSettings };
  },

  async testWhatsapp(mobile: string) {
    await delay(800);
    requireAdmin();
    if (!whatsappSettings.hasApiKey && !whatsappSettings.hasPassword) throw new Error('Save the WhatsApp details first.');
    const to = `+91 ******${mobile.replace(/\D/g, '').slice(-4)}`;
    whatsappMessages = [{ id: Date.now(), to, purpose: 'test', status: 'delivered', sentAt: new Date().toISOString() }, ...whatsappMessages];
    return { sent: true, to, code: '482913' };
  },

  async getAccountForm(): Promise<AccountForm> {
    await delay(200);
    requireAdmin();
    return structuredClone(accountForm);
  },

  async saveAccountForm(fields: AccountField[]): Promise<AccountForm> {
    await delay(500);
    requireAdmin();
    const sf = fields.map((f) => f.sfField.toLowerCase());
    if (new Set(sf).size !== sf.length) throw new Error('Two fields are saved to the same Salesforce field.');
    const keys = fields.map((f) => f.endpointKey.toLowerCase()).filter(Boolean);
    if (new Set(keys).size !== keys.length) throw new Error('Two fields are sent with the same endpoint key.');
    const missing = CORE_ACCOUNT_KEYS.filter((k) => !fields.some((f) => f.key === k));
    if (missing.length) throw new Error("Core fields can't be removed.");
    const bad = fields.find((f) => f.type === 'picklist' && !f.options.length);
    if (bad) throw new Error(`“${bad.label}” is a dropdown, so it needs at least one option.`);
    accountForm = { ...accountForm, fields: structuredClone(fields), customized: true };
    return structuredClone(accountForm);
  },

  async resetAccountForm(): Promise<AccountForm> {
    await delay(300);
    requireAdmin();
    accountForm = { ...accountForm, fields: defaultAccountFields(), customized: false };
    return structuredClone(accountForm);
  },

  async getLeadForm(): Promise<LeadForm> {
    await delay(200);
    requireAdmin();
    return structuredClone(leadForm);
  },

  async saveLeadForm(fields: LeadField[]): Promise<LeadForm> {
    await delay(500);
    requireAdmin();
    const sf = fields.map((f) => f.sfField.toLowerCase());
    if (new Set(sf).size !== sf.length) throw new Error('Two fields are sent to the same Salesforce field.');
    const bad = fields.find((f) => f.type === 'picklist' && !f.options.length);
    if (bad) throw new Error(`“${bad.label}” is a dropdown, so it needs at least one option.`);
    leadForm = { fields: structuredClone(fields), alwaysRequired: ALWAYS_REQUIRED, customized: true };
    return structuredClone(leadForm);
  },

  async resetLeadForm(): Promise<LeadForm> {
    await delay(300);
    requireAdmin();
    leadForm = { fields: defaultLeadFields(), alwaysRequired: ALWAYS_REQUIRED, customized: false };
    return structuredClone(leadForm);
  },

  async listSalesManagers(): Promise<SalesManager[]> {
    await delay(200);
    requireAdmin();
    return managers.map((m) => ({ ...m }));
  },

  async addSalesManager(name: string, email: string, role: ManagerRole, projectIds: string[], password?: string): Promise<SalesManager> {
    await delay(400);
    requireAdmin();
    const address = email.trim().toLowerCase();
    if (managers.some((m) => m.email === address)) throw new Error('This person is already on the list.');
    const manager = { id: nextManagerId++, name: name.trim(), email: address, role, createdAt: new Date().toISOString(), hasPassword: !!password, projectIds };
    managers = [...managers, manager].sort((x, y) => x.name.localeCompare(y.name));
    return manager;
  },

  async updateSalesManager(id: number, { password, projectIds, ...changes }: SalesManagerEdit): Promise<SalesManager> {
    await delay(300);
    requireAdmin();
    const email = changes.email.trim().toLowerCase();
    const other = managers.find((m) => m.email === email && m.id !== id);
    if (other) throw new Error(`${other.name} already uses this email.`);
    managers = managers
      .map((m) => (m.id === id ? { ...m, ...changes, email, projectIds: projectIds ?? m.projectIds, hasPassword: m.hasPassword || !!password } : m))
      .sort((x, y) => x.name.localeCompare(y.name));
    return managers.find((m) => m.id === id)!;
  },

  async removeSalesManager(id: number) {
    await delay(300);
    requireAdmin();
    managers = managers.filter((m) => m.id !== id);
  },

  async testEmail(to?: string) {
    await delay(800);
    requireAdmin();
    if (!emailSettings.hasPassword) throw new Error('Save the email and app password first.');
    return { sent: true, to: to ?? session!.user.email };
  },

  async listProjects(): Promise<ProjectRef[]> {
    await delay(150);
    requireAdmin();
    return projects.map(({ id, name }) => ({ id, name }));
  },

  async listProjectsWithAccess(): Promise<ProjectWithAccess[]> {
    await delay(250);
    requireAdmin();
    return projects.map((p) => {
      const a = projectAccess.get(p.id);
      return {
        ...p,
        projectType: 'Residential',
        access: a ? { restricted: a.restricted, brokerIds: [...a.brokerIds] } : { restricted: false, brokerIds: [] },
        media: mediaFor(p.id),
        salesManagers: managersOf(p.id),
        brokerage: session!.user.role === 'sales_manager' ? undefined : termsOf(p.id),
      };
    });
  },

  async uploadProjectImage(id: string, kind: MediaKind, file: File): Promise<ProjectMedia> {
    await delay(700);
    requireAdmin();
    if (!/^image\/(png|jpeg|webp)$/.test(file.type)) throw new Error('Use a PNG, JPG or WebP image.');
    const limitMb = kind === 'icon' ? 1 : 5;
    if (file.size > limitMb * 1024 * 1024) throw new Error(`The image is too large. The limit is ${limitMb} MB.`);
    const m = mediaFor(id);
    projectMedia.set(id, { ...m, [kind === 'icon' ? 'iconUrl' : 'coverUrl']: URL.createObjectURL(file) });
    return mediaFor(id);
  },

  async removeProjectImage(id: string, kind: MediaKind): Promise<ProjectMedia> {
    await delay(300);
    requireAdmin();
    const m = mediaFor(id);
    projectMedia.set(id, { ...m, [kind === 'icon' ? 'iconUrl' : 'coverUrl']: undefined });
    return mediaFor(id);
  },

  async setSalesforceDocs(id: string, show: boolean): Promise<ProjectMedia> {
    await delay(300);
    requireAdmin();
    projectMedia.set(id, { ...mediaFor(id), showSalesforceDocs: show });
    return mediaFor(id);
  },

  async setProjectVideos(id: string, videos: Pick<ProjectVideo, 'id' | 'title' | 'url'>[]): Promise<ProjectMedia> {
    await delay(500);
    requireAdmin();
    if (videos.length > 10) throw new Error('Add at most 10 videos.');
    const clean = videos.map((v, i) => {
      if (!/^https:\/\/[^\s/]+/.test(v.url.trim())) throw new Error(`Video ${i + 1}: enter a full https:// link (e.g. a YouTube link).`);
      if (!v.title.trim()) throw new Error(`Video ${i + 1}: add a title.`);
      const yt = YT.exec(v.url)?.[1];
      return {
        id: v.id || `v${Date.now()}${i}`,
        title: v.title.trim(),
        url: v.url.trim(),
        thumbnailUrl: yt ? `https://img.youtube.com/vi/${yt}/hqdefault.jpg` : undefined,
      };
    });
    projectMedia.set(id, { ...mediaFor(id), videos: clean });
    return mediaFor(id);
  },

  async setProjectAccess(id: string, access: ProjectAccess): Promise<ProjectAccess> {
    await delay(500);
    requireAdmin();
    if (!projects.some((p) => p.id === id)) throw new Error('Project not found');
    const saved = { restricted: access.restricted, brokerIds: access.restricted ? [...new Set(access.brokerIds)].sort() : [] };
    projectAccess.set(id, saved);
    return { ...saved, brokerIds: [...saved.brokerIds] };
  },

  async setProjectBrokerage(id: string, terms: { brokeragePercent?: number; withdrawablePercent?: number }): Promise<BrokerageTerms> {
    await delay(300);
    requireAdmin();
    const valid = (v?: number) => v == null || (v >= 0 && v <= 100 && Math.round(v * 100) === v * 100);
    if (!valid(terms.brokeragePercent) || !valid(terms.withdrawablePercent)) throw new Error('Enter a percentage from 0 to 100, with at most 2 decimals.');
    const was = termsOf(id);
    const rate = terms.brokeragePercent ?? was.brokeragePercent;
    brokerageTerms.set(id, { brokeragePercent: rate, withdrawablePercent: terms.withdrawablePercent ?? was.withdrawablePercent });
    // Bookings made before the project had a rate take the first one.
    for (const b of mockBookings) if (b.projectId === id && b.rate == null && rate != null) b.rate = rate;
    return { ...termsOf(id), updatedBy: session?.user.name ?? 'Admin', updatedAt: new Date().toISOString() };
  },

  async listBrokerage(q: { status?: BrokerageFilter; projectId?: string }) {
    await delay(250);
    requireAdmin();
    const all = mockBookings.map(bookingRecord).filter((r) => !q.projectId || r.projectId === q.projectId);
    const pending = (r: BrokerageRecord) => r.status === 'awaiting_amount' || r.status === 'awaiting_rate';
    const records = all
      .filter((r) => !q.status || q.status === 'all' || (q.status === 'pending' ? pending(r) : r.status === q.status))
      .sort((a, b) => b.bookedAt.localeCompare(a.bookedAt));
    return { summary: brokerageSummary(records), records };
  },

  async listWithdrawals(status: WithdrawalFilter) {
    await delay(250);
    requireAdmin();
    const open = (w: Withdrawal) => w.status === 'requested' || w.status === 'acknowledged';
    const rows = mockWithdrawals.filter((w) => (status === 'all' ? true : status === 'open' ? open(w) : w.status === status));
    rows.sort((a, b) => (status === 'open' ? a.createdAt.localeCompare(b.createdAt) : b.createdAt.localeCompare(a.createdAt)));
    return { waiting: mockWithdrawals.filter((w) => w.status === 'requested').length, records: rows.map((w) => ({ ...w })) };
  },

  async acknowledgeWithdrawal(id: number): Promise<Withdrawal> {
    await delay(300);
    requireAdmin();
    const w = mockWithdrawals.find((x) => x.id === id);
    if (!w) throw new Error('Withdrawal request not found');
    if (w.status !== 'requested') throw new Error(`This request is already ${w.status}.`);
    Object.assign(w, { status: 'acknowledged', acknowledgedAt: new Date().toISOString(), acknowledgedBy: session?.user.name ?? 'Admin' });
    return { ...w };
  },

  async rejectWithdrawal(id: number, reason: string): Promise<Withdrawal> {
    await delay(300);
    requireAdmin();
    const w = mockWithdrawals.find((x) => x.id === id);
    if (!w) throw new Error('Withdrawal request not found');
    if (w.status !== 'requested' && w.status !== 'acknowledged') throw new Error(`This request is already ${w.status}.`);
    Object.assign(w, { status: 'rejected', rejectedAt: new Date().toISOString(), rejectedBy: session?.user.name ?? 'Admin', rejectReason: reason.trim() });
    return { ...w };
  },

  async closeWithdrawal(id: number, reference?: string): Promise<Withdrawal> {
    await delay(300);
    requireAdmin();
    const w = mockWithdrawals.find((x) => x.id === id);
    if (!w) throw new Error('Withdrawal request not found');
    if (w.status !== 'acknowledged') throw new Error(w.status === 'requested' ? 'Approve the request first.' : `This request is already ${w.status}.`);
    Object.assign(w, { status: 'paid', paidAt: new Date().toISOString(), paidBy: session?.user.name ?? 'Admin', reference: reference?.trim() || null });
    // Paying the first part in full opens the rest.
    const b = mockBookings.find((x) => x.leadId === w.leadId);
    const r = b && bookingRecord(b);
    const paid = mockWithdrawals.filter((x) => x.leadId === w.leadId && x.status === 'paid').reduce((n, x) => n + x.amount, 0);
    const opened = r && r.status === 'on_hold' && paid >= r.withdrawable ? r.onHold : 0;
    if (b && opened) b.releasedAt = new Date().toISOString();
    return { ...w, opened };
  },

  async listProjectContent(id: string): Promise<ProjectContent[]> {
    await delay(200);
    requireAdmin();
    return projectContent.filter((c) => c.projectId === id);
  },

  async addProjectContent(id: string, item: { kind: ContentKind; title: string; description?: string; validUntil?: string; file?: File }) {
    await delay(500);
    requireAdmin();
    const added: ProjectContent & { projectId: string } = {
      projectId: id,
      id: `C${Date.now()}${Math.random()}`,
      kind: item.kind,
      title: item.title.trim() || (item.file?.name.replace(/\.[^.]+$/, '') ?? ''),
      description: item.description,
      validUntil: item.validUntil || null,
      expired: false,
      url: item.file ? URL.createObjectURL(item.file) : undefined,
      extension: item.file?.name.split('.').pop(),
      size: item.file?.size,
      createdAt: new Date().toISOString(),
      createdBy: session!.user.name,
    };
    projectContent = [added, ...projectContent];
  },

  async removeProjectContent(item: string) {
    await delay(300);
    requireAdmin();
    projectContent = projectContent.filter((c) => c.id !== item);
  },

  async listLeadRequests(status: LeadRequestStatus | ''): Promise<LeadRequest[]> {
    await delay();
    requireAdmin();
    return leadRequests.filter((r) => !status || r.approvalStatus === status).map(masked);
  },

  async approveLeadRequest(id: string, acceptDuplicate: boolean, rejectOthers: boolean): Promise<number> {
    await delay(500);
    requireAdmin();
    const r = pendingRequest(id);
    if (r.isDuplicate && !acceptDuplicate) throw new Error('This customer is already registered.');
    r.approvalStatus = 'Approved';
    r.decidedBy = 'Portal Admin';
    r.leadId = `00Q${Date.now()}`;
    enquiries.unshift({ ...r, id: r.leadId, enquiryNumber: r.leadId });
    return rejectOthers ? rejectWaiting(r.mobile) : 0;
  },

  async rejectLeadRequest(id: string, reason: string, keepExisting: boolean): Promise<number> {
    await delay(500);
    requireAdmin();
    const r = pendingRequest(id);
    r.approvalStatus = 'Rejected';
    r.decidedBy = 'Portal Admin';
    r.rejectionReason = reason;
    return keepExisting ? rejectWaiting(r.mobile) : 0;
  },
};

function rejectWaiting(mobile: string) {
  const others = leadRequests.filter((r) => r.mobile === mobile && r.approvalStatus === 'Pending');
  for (const r of others) r.approvalStatus = 'Rejected';
  return others.length;
}


// A new lead and a duplicate waiting for approval, so the Leads page shows what they look like.
const leadRequests: LeadRequest[] = [
  {
    id: 'LRQ0DEMO0000001',
    firstName: 'Ishita',
    lastName: 'Bose',
    mobile: '9874400112',
    email: 'ishita.bose@example.com',
    projectId: projects[0]!.id,
    projectName: projects[0]!.name,
    brokerId: brokers[0]!.id,
    brokerName: brokers[0]!.accountName,
    status: 'New',
    createdDate: daysAgo(0.2),
    approvalStatus: 'Pending',
    isDuplicate: false,
    linked: [],
    details: [
      { label: 'First name', value: 'Ishita' },
      { label: 'Last name', value: 'Bose' },
      { label: 'Mobile', value: '9874400112' },
      { label: 'Email', value: 'ishita.bose@example.com' },
      { label: 'Project', value: projects[0]!.name },
      { label: 'Address', value: 'Not provided' },
      { label: 'Channel Partner', value: brokers[0]!.accountName },
    ],
  },
  {
    id: 'LRQ0DEMO0000002',
    firstName: 'Rohan',
    lastName: 'Dutta',
    mobile: '9874400345',
    projectId: projects[1]!.id,
    projectName: projects[1]!.name,
    brokerId: brokers[1]!.id,
    brokerName: brokers[1]!.accountName,
    status: 'New',
    createdDate: daysAgo(0.1),
    approvalStatus: 'Pending',
    isDuplicate: true,
    linked: [
      {
        id: '00QDEMO00000345',
        kind: 'lead',
        active: true,
        current: false,
        customer: 'Rohan Dutta',
        project: projects[0]!.name,
        partnerId: brokers[0]!.id,
        broker: brokers[0]!.accountName,
        submitted: daysAgo(40),
        status: 'Visit Done',
        visit: { state: 'done', date: daysAgo(12) },
        first: 'done',
        steps: [
          { label: 'New', date: daysAgo(40), by: 'Channel Partner App' },
          { label: 'Site Visit', date: daysAgo(15), by: 'Salesforce' },
          { label: 'Visit Done', date: daysAgo(12), by: 'Salesforce' },
        ],
      },
      {
        id: 'LRQ0DEMO0000002',
        kind: 'request',
        active: true,
        current: true,
        canDecide: true,
        customer: 'Rohan Dutta',
        project: projects[1]!.name,
        partnerId: brokers[1]!.id,
        broker: brokers[1]!.accountName,
        submitted: daysAgo(0.1),
        status: 'Awaiting approval',
        visit: { state: 'requested', date: daysAgo(-5) },
        first: null,
        steps: [{ label: 'Submitted for approval', date: daysAgo(0.1), by: brokers[1]!.accountName }],
      },
    ],
    details: [
      { label: 'First name', value: 'Rohan' },
      { label: 'Last name', value: 'Dutta' },
      { label: 'Mobile', value: '9874400345' },
      { label: 'Project', value: projects[1]!.name },
      { label: 'Channel Partner', value: brokers[1]!.accountName },
    ],
  },
];

function pendingRequest(id: string): LeadRequest {
  const r = leadRequests.find((x) => x.id === id);
  if (!r) throw new Error('Lead request not found');
  if (r.approvalStatus !== 'Pending') throw new Error(`This lead was already ${r.approvalStatus.toLowerCase()}.`);
  return r;
}

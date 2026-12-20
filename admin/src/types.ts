// Domain models for the admin portal. Field names mirror the mobile app's models;
// see src/api/mappers.ts for the Salesforce field translation.

/**
 * Partner_Status__c. A registration from the app waits here as Pending Approval; when an admin or sales manager
 * approves it, the account is created in Salesforce and the broker is Active. If Salesforce doesn't take
 * it, it stays Approved with `syncError` set until an admin retries.
 */
export type BrokerStatus = 'Active' | 'Pending Approval' | 'Approved' | 'Inactive' | 'Rejected';

/** Salesforce's Lead Status picklist, in funnel order. New is the default; Qualified is "converted". */
export const ENQUIRY_STATUSES = [
  'New',
  'Working',
  'Follow up',
  'Unanswered',
  'Not Reachable',
  'Nurturing',
  'Visit confirmed',
  'Qualified',
  'Unqualified',
  'DND',
  'No action needed',
] as const;
export type EnquiryStatus = (typeof ENQUIRY_STATUSES)[number];

export interface BrokerDocument {
  /** Account form field key. */
  key: string;
  label: string;
  number?: string | null;
  /** Null when nothing was uploaded for this number. */
  id: number | null;
  filename?: string | null;
}

/** Channel Partner (Salesforce Account, Record Type = "Channel Partner"). */
export interface Broker {
  id: string;
  accountName: string;
  status: BrokerStatus;
  cpMobile: string;
  countryCode?: string;
  cpEmail: string;
  cpAddress?: string;
  website?: string;
  reraNo: string;
  pan: string;
  gstin?: string;
  ownerName?: string;
  createdDate?: string;
  /** From Salesforce's project object: the broker has been added and can log in to the app. */
  addedInSalesforce: boolean;
  /** Approved, but creating the account in Salesforce failed: Salesforce's message. */
  syncError?: string;
  /** For brokers who registered in the app: each number they gave, with the document uploaded for it, if any. */
  documents: BrokerDocument[];
  /** Only a RERA application number so far: they can't submit leads until the RERA number is recorded. */
  reraPending: boolean;
  /** The broker deleted their account in the app, at this time: they can't log in until an admin restores it. */
  deletedAt?: string;
  /** Every field as Salesforce (or the pending registration) has it, by Account API name. */
  raw: Record<string, unknown>;
}

export interface BrokerStats {
  enquiries: number;
  open: number;
  siteVisits: number;
  /** Visit confirmed, date still ahead (or not set). */
  visitsConfirmed: number;
  /** Visit confirmed or Qualified, and the site visit date has passed. */
  visitsDone: number;
  /** Qualified: Salesforce's converted Lead Status. */
  bookings: number;
  /** Booked: Opportunity stage Booked or Closed Won. */
  booked: number;
  lost: number;
  lastEnquiryDate?: string;
}

/** The projects a broker sees in the app. `all`: every one, also ones added later. */
export interface BrokerProjectChoice {
  all: boolean;
  projectIds: string[];
}

export interface BrokerWithStats extends Broker {
  stats: BrokerStats;
  /** On the broker's own page. An HOD only gets their own projects. */
  projectAccess?: BrokerProjectChoice;
}

export interface Enquiry {
  id: string;
  enquiryNumber?: string;
  firstName: string;
  lastName: string;
  /** Masked for the portal, e.g. 98XXXXXX45: admins and sales managers never see a customer's full number. */
  mobile: string;
  /** The same for every lead of one customer (from the full number), to group them without showing it. */
  customerKey?: string;
  email?: string;
  projectId: string;
  projectName?: string;
  configuration?: string;
  budget?: string;
  brokerId: string;
  brokerName?: string;
  status: EnquiryStatus;
  /** Once converted: the Opportunity's Stage (Visit Done, Booked, ...), a separate picklist from the status. */
  opportunityStage?: string;
  /** The site visit Salesforce scheduled. */
  siteVisitDate?: string;
  createdDate: string;
  lastModifiedDate?: string;
}

export interface ProjectRef {
  id: string;
  name: string;
}

/** Who sees a project in the broker app. Not restricted = every broker. Restricted with no ids = hidden from all. */
export interface ProjectAccess {
  restricted: boolean;
  brokerIds: string[];
}

export interface ProjectVideo {
  id: string;
  title: string;
  url: string;
  /** Set for YouTube links. */
  thumbnailUrl?: string;
}

/** What the admin added to make a project look good in the app. */
export interface ProjectMedia {
  iconUrl?: string;
  coverUrl?: string;
  videos: ProjectVideo[];
  /** Salesforce's own image, used as the cover when no cover is uploaded. */
  salesforceImageUrl?: string;
  /** Brokers see the documents and files Salesforce holds for the project. Off until an admin or HOD turns it on. */
  showSalesforceDocs: boolean;
  /** How many documents and files Salesforce has for the project. */
  salesforceDocuments: number;
}

export type MediaKind = 'icon' | 'cover';

/** "head" = HOD. Both work on their own projects only: sales managers decide leads and upload content, HODs run them as an admin would. */
export type ManagerRole = 'head' | 'sales_manager';

/** An HOD or sales manager assigned to a project. */
export interface ProjectManager {
  id: number;
  name: string;
  email: string;
  role: ManagerRole;
}

export type ContentKind = 'scheme' | 'photo' | 'document' | 'video';

/** A scheme, photo, document or video uploaded for a project, shown to brokers in the app. */
export interface ProjectContent {
  id: string;
  kind: ContentKind;
  title: string;
  description?: string | null;
  /** A scheme's last day, YYYY-MM-DD. */
  validUntil?: string | null;
  expired: boolean;
  url?: string;
  extension?: string | null;
  size?: number | null;
  createdAt: string;
  createdBy?: string | null;
}

/** A project Salesforce makes available to the app, with the admin's visibility setting and media. */
export interface ProjectWithAccess extends ProjectRef {
  location?: string;
  projectType?: string;
  access: ProjectAccess;
  media: ProjectMedia;
  /** Its HODs and sales managers. */
  salesManagers: ProjectManager[];
  /** Missing for sales managers, who don't see brokerage. */
  brokerage?: BrokerageTerms;
}

/** A project's brokerage: % of the booking amount, and how much of it brokers can withdraw at once (the rest once that's paid). */
export interface BrokerageTerms {
  /** Not set yet: bookings wait for it. */
  brokeragePercent: number | null;
  /** Default 90. */
  withdrawablePercent: number;
  holdPercent: number;
  updatedBy?: string | null;
  updatedAt?: string | null;
}

/** on_hold: the first part hasn't been paid in full, so the rest isn't withdrawable yet. released: all of it is. */
export type BrokerageStatus = 'awaiting_amount' | 'awaiting_rate' | 'on_hold' | 'released' | 'cancelled';

/** A booking and the broker's brokerage on it. Amounts in rupees, locked at the terms in force when it was booked. */
export interface BrokerageRecord {
  leadId: string;
  opportunityId?: string | null;
  customer: string | null;
  projectId: string;
  projectName?: string | null;
  partnerId: string;
  partnerName?: string | null;
  bookedAt: string;
  bookingAmount: number | null;
  brokeragePercent: number | null;
  withdrawablePercent: number | null;
  status: BrokerageStatus;
  /** Null until the booking has an amount and a rate. */
  brokerage: number | null;
  withdrawable: number;
  /** The part that opens once the first part is paid. */
  onHold: number;
  holdReleasedAt?: string | null;
  holdReleasedBy?: string | null;
  cancelledAt?: string | null;
}

export interface BrokerageSummary {
  bookings: number;
  totalBrokerage: number;
  withdrawable: number;
  onHold: number;
  /** Bookings without an amount or a rate yet. */
  pending: number;
  cancelled: number;
}

export type BrokerageFilter = 'all' | 'on_hold' | 'released' | 'pending' | 'cancelled';

/** acknowledged = approved, not paid yet. */
export type WithdrawalStatus = 'requested' | 'acknowledged' | 'paid' | 'cancelled' | 'rejected';
export type WithdrawalFilter = 'open' | WithdrawalStatus | 'all';

/** One booking's withdrawals, in rupees: its withdrawable part, requested (not paid yet), paid, and what's left. */
export interface WithdrawalBalance {
  withdrawable: number;
  requested: number;
  paid: number;
  available: number;
}

/** A broker's request to be paid the brokerage on one booking. Admins and HODs approve or reject it, transfer the money, then close it as paid. */
export interface Withdrawal {
  id: number;
  /** The booking (lead) it's for: each booking is withdrawn on its own. */
  leadId: string;
  customer?: string | null;
  projectName?: string | null;
  partnerId: string;
  partnerName?: string | null;
  /** Rupees. */
  amount: number;
  note?: string | null;
  status: WithdrawalStatus;
  /** Names of the files the broker attached, in order. */
  bills: string[];
  createdAt: string;
  acknowledgedAt?: string | null;
  acknowledgedBy?: string | null;
  paidAt?: string | null;
  paidBy?: string | null;
  /** The transfer's UTR or reference. */
  reference?: string | null;
  cancelledAt?: string | null;
  rejectedAt?: string | null;
  rejectedBy?: string | null;
  /** Shown to the broker. */
  rejectReason?: string | null;
  /** On closing: the rest of the booking's brokerage, if this payment made it withdrawable. */
  opened?: number;
  /** The booking's figures now, to check the request against. */
  booking?: WithdrawalBalance;
}

export type LeadRequestStatus = 'Pending' | 'Approved' | 'Rejected';

/** One of a customer's leads and submissions (same mobile number), to compare when there are several. */
export interface LinkedLead {
  id?: string | null;
  /** lead: in Salesforce, from the app; request: submitted for approval; salesforce: only Salesforce knows it. */
  kind: 'lead' | 'request' | 'salesforce';
  /** In play: a lead, or a submission still waiting (a rejected one is only shown). */
  active: boolean;
  /** The submission this list came with. */
  current: boolean;
  /** Waiting, and this reviewer may decide it. */
  canDecide?: boolean;
  partnerId?: string | null;
  customer?: string | null;
  project?: string | null;
  broker?: string | null;
  submitted?: string | null;
  status?: string | null;
  /** done: Salesforce says the customer came; passed: only the date has passed; requested: the lead form's date. */
  visit: { state: 'done' | 'passed' | 'planned' | 'requested' | null; date?: string | null };
  /** done: their site visit was the first; date: none is done, theirs has the earliest date. */
  first: 'done' | 'date' | null;
  steps: { label?: string | null; date?: string | null; by?: string | null; note?: string | null }[];
}

/** A broker's lead waiting for an admin's or sales manager's approval (not in Salesforce yet), or decided. */
export interface LeadRequest extends Enquiry {
  /** Everything the broker entered, by lead form label. */
  details: { label: string; value: string }[];
  /** The customer has another lead or waiting submission: approving needs an explicit choice. */
  isDuplicate: boolean;
  /** The site visit date the broker asked for, YYYY-MM-DD. */
  requestedVisit?: string;
  /** Every lead and submission of this customer, this one included; empty when it's the only one. */
  linked: LinkedLead[];
  approvalStatus: LeadRequestStatus;
  rejectionReason?: string;
  decidedBy?: string;
  /** The Salesforce lead, once approved. */
  leadId?: string;
  /** Why Salesforce didn't take it when it was approved (it stays pending). */
  syncError?: string;
}

export interface Overview {
  /** False while the backend can't read enquiries from Salesforce; enquiry figures are then 0. */
  enquiriesConnected: boolean;
  activeBrokers: number;
  pendingApprovals: number;
  enquiries: number;
  siteVisits: number;
  /** Visit confirmed, date still ahead (or not set). */
  visitsConfirmed: number;
  /** Visit confirmed or Qualified, and the site visit date has passed. */
  visitsDone: number;
  bookings: number;
  /** Booked: Opportunity stage Booked or Closed Won. */
  booked: number;
  pipeline: { status: EnquiryStatus; count: number }[];
  /** Oldest month first; `month` is YYYY-MM. */
  monthly: { month: string; enquiries: number; bookings: number; booked: number }[];
  topBrokers: BrokerWithStats[];
  byProject: { projectId: string; projectName: string; enquiries: number; siteVisits: number; bookings: number; booked: number }[];
}

export interface EnquiryFilters {
  search?: string;
  status?: EnquiryStatus;
  brokerId?: string;
  projectId?: string;
  /** YYYY-MM-DD, inclusive. */
  from?: string;
  to?: string;
  /** As the Overview counts them: site visit coming up or done, or the opportunity booked. */
  stage?: LeadStage;
  /** Several projects, comma separated (from the Overview). */
  projects?: string;
}

export type LeadStage = 'visit_confirmed' | 'visit_done' | 'booked';

export type EmailProvider = 'google' | 'microsoft' | 'other';
export type SmtpSecurity = 'starttls' | 'ssl' | 'none';

/** The SMTP account login codes are sent from. The app password is never returned. */
/** What "Send a test email" sends: a short message, or a sample of a notification. */
export type TestEmailKind = 'simple' | 'registration' | 'lead' | 'booked' | 'claim';

export interface EmailSettings {
  /** admin = saved in this portal; env = the server's .env; none = codes only go to the server log. */
  source: 'admin' | 'env' | 'none';
  configured: boolean;
  provider?: EmailProvider;
  email?: string;
  host?: string;
  port?: number;
  security?: SmtpSecurity;
  fromName?: string;
  hasPassword: boolean;
  /** The saved password can't be decrypted (the server's secret key changed): enter it again. */
  passwordUnreadable?: boolean;
  updatedAt?: string;
  updatedBy?: string;
}

export interface EmailSettingsInput {
  provider: EmailProvider;
  email: string;
  /** Empty keeps the saved password. */
  appPassword?: string;
  fromName: string;
  host?: string;
  port?: number;
  security?: SmtpSecurity;
}

/** The Gupshup account login codes are sent by SMS from. The password is never returned. */
export type SmsProvider = 'smscannon' | 'gupshup';

export interface SmsSettings {
  /** admin = saved in this portal; env = the server's .env; none = codes only go to the server log. */
  source: 'admin' | 'env' | 'none';
  configured: boolean;
  /** Which company sends the SMS. Older servers don't say: Gupshup. */
  provider?: SmsProvider;
  /** An SMSCannon API key is saved (never returned). */
  hasApiKey?: boolean;
  /** Saved and readable: a test SMS can be sent. */
  ready?: boolean;
  userid?: string;
  /** To paste into the Gupshup account, so it reports whether each SMS arrived. */
  deliveryReportUrl?: string;
  /** 6-letter DLT header, e.g. AMBNEO. */
  senderId?: string;
  /** DLT Principal Entity ID. */
  entityId?: string;
  /** DLT Template ID of the approved OTP template. */
  templateId?: string;
  /** The approved template text, with {code} where the DLT template has {#var#}. */
  template: string;
  hasPassword: boolean;
  /** The saved password can't be decrypted (the server's secret key changed): enter it again. */
  passwordUnreadable?: boolean;
  updatedAt?: string;
  updatedBy?: string;
}

/** A login or test SMS or WhatsApp message and what became of it. */
export interface SmsMessage {
  id: number;
  /** Only the last 4 digits. */
  to: string;
  purpose: 'login' | 'test';
  /** accepted: Gupshup took it, no delivery report yet. */
  status: 'accepted' | 'refused' | 'sent' | 'delivered' | 'read' | 'failed' | 'unknown';
  detail?: string | null;
  sentAt: string;
  reportedAt?: string | null;
}

export interface SmsSettingsInput {
  provider: SmsProvider;
  /** Gupshup only. */
  userid: string;
  /** Gupshup only. Empty keeps the saved password. */
  password?: string;
  /** SMSCannon only. Empty keeps the saved key. */
  apiKey?: string;
  senderId: string;
  entityId: string;
  templateId: string;
  template: string;
}

/** One Salesforce Lead status or Opportunity stage, and whether brokers see it in the app. */
export interface StatusOption {
  value: string;
  visible: boolean;
}

/** Which statuses brokers see. Everything is visible until an admin hides it. */
export interface StatusVisibility {
  leadStatuses: StatusOption[];
  opportunityStages: StatusOption[];
  updatedAt?: string | null;
  updatedBy?: string | null;
}

export interface StatusVisibilityInput {
  hiddenStatuses: string[];
  hiddenStages: string[];
}

/** Which customers brokers may submit. A booked customer never; after a site visit, not for this many days (0 = no block). */
export interface LeadRules {
  blockAfterVisitDays: number;
  updatedAt?: string | null;
  updatedBy?: string | null;
}

export type WhatsAppMethod = 'api_key' | 'password';

/** The Gupshup WhatsApp account mobile login codes can be sent from. The API key and password are never returned. */
export interface WhatsAppSettings {
  /** Switched on: mobile login codes go by WhatsApp instead of SMS. */
  enabled: boolean;
  /** Codes are going by WhatsApp right now (switched on and the saved key can be read). */
  active: boolean;
  /** How the Gupshup account signs in. */
  method: WhatsAppMethod;
  /** To save in the Gupshup console for delivery events. Private. */
  deliveryReportUrl?: string;
  /** method "password": the WhatsApp account's user ID, the approved text ({code} = the code) and footer. */
  userid?: string;
  body: string;
  footer: string;
  /** Mark a broker's number as opted in when Gupshup refuses it for not being. */
  autoOptIn: boolean;
  hasPassword: boolean;
  /** method "api_key": business number with country code, e.g. 916292224947. */
  source?: string;
  /** Gupshup app name the number belongs to. */
  appName?: string;
  /** Gupshup ID of the approved Authentication template. */
  templateId?: string;
  /** The template has a "Copy code" button (the code is sent for it too). */
  codeInButton: boolean;
  hasApiKey: boolean;
  /** The saved key or password can't be decrypted (the server's secret key changed): enter it again. */
  apiKeyUnreadable?: boolean;
  updatedAt?: string;
  updatedBy?: string;
}

export interface WhatsAppSettingsInput {
  method: WhatsAppMethod;
  userid: string;
  /** Empty keeps the saved password. */
  password?: string;
  body: string;
  footer: string;
  autoOptIn: boolean;
  /** Empty keeps the saved key. */
  apiKey?: string;
  source: string;
  appName: string;
  templateId: string;
  codeInButton: boolean;
  enabled: boolean;
}

export type LeadFieldType = 'text' | 'textarea' | 'phone' | 'email' | 'date' | 'number' | 'picklist' | 'project';

/** One field of the broker app's "create lead" form, sent to the Salesforce Lead field `sfField`. */
export interface LeadField {
  key: string;
  label: string;
  sfField: string;
  /** JSON key Salesforce's leads endpoint expects; empty = not sent (kept with our copy of the lead). */
  endpointKey: string;
  type: LeadFieldType;
  required: boolean;
  enabled: boolean;
  core: boolean;
  options: string[];
  placeholder?: string | null;
}

export type AccountFieldType =
  | 'text'
  | 'textarea'
  | 'mobile'
  | 'tel'
  | 'email'
  | 'number'
  | 'picklist'
  | 'url'
  | 'pan'
  | 'gstin'
  | 'pincode';
export type AccountSection = 'business' | 'contact';

/**
 * One field of the app's registration form: stored on the Salesforce Account field `sfField`, and sent to
 * Salesforce's broker-accounts endpoint as `endpointKey` ("block.key" = inside a nested object;
 * empty = not sent to the endpoint).
 */
export interface AccountField {
  key: string;
  label: string;
  sfField: string;
  endpointKey: string;
  type: AccountFieldType;
  section: AccountSection;
  required: boolean;
  enabled: boolean;
  core: boolean;
  options: string[];
  placeholder?: string | null;
  defaultValue?: string | null;
}

export interface AccountForm {
  fields: AccountField[];
  /** Name, mobile, email: always on and required, Salesforce field fixed. */
  coreKeys: string[];
  sections: Record<AccountSection, string>;
  customized: boolean;
}

export interface LeadForm {
  fields: LeadField[];
  /** Core field keys whose "required" can't be switched off. */
  alwaysRequired: string[];
  /** False while the form is still the default. */
  customized: boolean;
}

/** An HOD or sales manager, on one or more projects. With a password, also uses the portal. */
export interface SalesManager {
  id: number;
  name: string;
  email: string;
  role: ManagerRole;
  createdAt?: string;
  /** Can also sign in to the portal, limited to their projects. */
  hasPassword?: boolean;
  projectIds: string[];
}

/** What an admin saves about one. Projects and password left out stay as they are. */
export interface SalesManagerEdit {
  name: string;
  email: string;
  role: ManagerRole;
  projectIds?: string[];
  password?: string;
}

export interface AdminUser {
  id: string;
  name: string;
  email: string;
  /** HODs and sales managers only see their projects, and no settings. Older sessions: admin. */
  role?: 'admin' | ManagerRole;
}

export interface AdminSession {
  token: string;
  user: AdminUser;
}

/** Settings -> Salesforce. */
export interface SalesforceOrg {
  orgId: string | null;
  instanceUrl: string;
  loginUrl: string;
  sandbox: boolean;
}

export interface RecordedOrg {
  orgId: string | null;
  instanceUrl?: string;
  sandbox: boolean;
  since: string;
  by?: string;
}

export interface ActivityCounts {
  leads: number;
  leadRequests: number;
  bookings: number;
  withdrawals: number;
}

export interface NotInOrg<T> {
  count: number;
  items: T[];
  activity: ActivityCounts;
}

export interface SalesforceStatus {
  mode: 'live' | 'mock';
  connected: boolean;
  error?: string | null;
  org?: SalesforceOrg | null;
  recordedOrg?: RecordedOrg | null;
  orgChanged: boolean;
  totals: ActivityCounts;
  brokersInDatabase: number;
  salesforce?: { brokers: number | null; projects: number | null };
  notInOrg?: {
    brokers: NotInOrg<{ id: string; name?: string | null; mobile?: string | null; leads: number }> | null;
    projects: NotInOrg<{ id: string; name?: string | null; leads: number; hasSetup: boolean }> | null;
  };
}

export interface SalesforceCleanInput {
  brokers: boolean;
  projects: boolean;
  allActivity: boolean;
  confirm: string;
}

export type SalesforceRemoved = ActivityCounts & { brokers: number; projects: number };

export type SalesforceEnv = 'production' | 'sandbox';

export interface SalesforceCredentialSet {
  saved: boolean;
  loginUrl: string;
  clientId?: string;
  partnerRecordTypeId?: string;
  partnerOwnerId?: string;
  hasClientSecret?: boolean;
  hasWebhookSecret?: boolean;
  secretsUnreadable?: boolean;
  updatedAt?: string | null;
  updatedBy?: string | null;
}

export interface SalesforceCredentials {
  /** The set this server uses; null = the SALESFORCE_* values in the server's .env. */
  active: SalesforceEnv | null;
  sets: Record<SalesforceEnv, SalesforceCredentialSet>;
  changedAt?: string | null;
  changedBy?: string | null;
}

export interface SalesforceCredentialsInput {
  loginUrl: string;
  clientId: string;
  /** Empty = keep the saved one. */
  clientSecret?: string;
  webhookSecret?: string;
  partnerRecordTypeId: string;
  partnerOwnerId: string;
}

export type SalesforceTestResult = SalesforceOrg & { warning?: string };

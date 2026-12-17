// App-side domain models. These are deliberately decoupled from Salesforce
// field API names — see src/api/salesforce/mappers.ts for the translation layer.

/**
 * Partner_Status__c. A self-registration goes Pending Approval -> Approved (by an admin)
 * -> Active once the admin has added the broker in Salesforce.
 */
export type BrokerStatus = 'Active' | 'Pending Approval' | 'Approved' | 'Inactive' | 'Rejected';

/** Channel Partner (Salesforce Account, Record Type = "Channel Partner"). */
export interface Broker {
  id: string;
  accountName: string;
  status: BrokerStatus;
  subSource?: string;
  website?: string;
  description?: string;
  cpMobile: string;
  countryCode?: string;
  cpEmail: string;
  cpAddress?: string;
  phone?: string;
  reraNo: string;
  pan: string;
  gstin?: string;
  industry?: string;
  ownerName?: string;
  createdDate?: string;
}

export type NewBrokerInput = Omit<Broker, 'id' | 'status' | 'ownerName' | 'createdDate'>;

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
/** The lead has been converted into a Salesforce Opportunity. */
export const isConverted = (e: Pick<Enquiry, 'opportunityId' | 'opportunityStage'>): boolean => !!(e.opportunityId || e.opportunityStage);

/** Closed without being qualified (shown as closed, not on the progress tracker). */
export const CLOSED_STATUSES: readonly EnquiryStatus[] = ['Unqualified', 'DND', 'No action needed'];
/** Visit confirmed or further: counted as site visits. */
export const SITE_VISIT_STATUSES: readonly EnquiryStatus[] = ['Visit confirmed', 'Qualified'];

export interface EnquiryStatusEvent {
  status: EnquiryStatus;
  /** The Opportunity stage at this point, once converted. */
  stage?: string;
  date: string; // ISO
  note?: string;
  by?: string;
}

/** Lead (Salesforce Lead). Code still calls it an enquiry. */
export interface Enquiry {
  id: string;
  enquiryNumber?: string;
  firstName: string;
  lastName: string;
  mobile: string;
  countryCode?: string;
  email?: string;
  projectId: string;
  projectName?: string;
  configuration?: string;
  budget?: string;
  preferredVisitDate?: string;
  /** Another site visit date Ambuja Neotia suggested when approving the lead, YYYY-MM-DD. */
  suggestedVisitDate?: string;
  /** The site visit Salesforce scheduled (date, or date and time), synced with the lead status. */
  siteVisitDate?: string;
  /** Set once Salesforce converts the lead into an Opportunity. */
  opportunityId?: string;
  /** The Lead Status the broker sees: the last one an admin hasn't hidden (undefined = none yet). */
  visibleStatus?: string;
  /** The Opportunity stage the broker sees, likewise. */
  visibleStage?: string;
  /** Once the lead is converted: the Opportunity's Stage (Visit Done, Booked, ...), a separate picklist. */
  opportunityStage?: string;
  remarks?: string;
  /**
   * Set while the lead waits for an admin or sales manager to approve it (not in Salesforce yet), or once they
   * rejected it. Undefined for leads in Salesforce.
   */
  approvalStatus?: 'Pending' | 'Rejected';
  /** The reviewer's reason, when rejected. */
  rejectionReason?: string;
  brokerId: string;
  brokerName?: string;
  /** Once booked: the broker's brokerage on it. */
  brokerage?: Brokerage;
  status: EnquiryStatus;
  createdDate: string;
  lastModifiedDate?: string;
}

export type LeadFieldType = 'text' | 'textarea' | 'phone' | 'email' | 'date' | 'number' | 'picklist' | 'project';

/**
 * One field of the "create lead" form. Admins define the form in the portal; `sfField` is the Salesforce
 * Lead field it's sent to. Core fields (name, mobile, email, project, site visit date, address) always exist.
 */
export interface LeadField {
  key: string;
  label: string;
  sfField: string;
  type: LeadFieldType;
  required: boolean;
  core: boolean;
  options: string[];
  placeholder?: string | null;
}

/** Values typed into the lead form, by field key. Dates are YYYY-MM-DD. */
export type LeadValues = Record<string, string>;

/** Waiting for approval, or rejected: not (yet) a Salesforce lead. */
export const awaitingApproval = (e: Pick<Enquiry, 'approvalStatus'>): boolean => !!e.approvalStatus;

export type NewEnquiryInput = Omit<
  Enquiry,
  'id' | 'enquiryNumber' | 'status' | 'createdDate' | 'lastModifiedDate' | 'projectName' | 'brokerId' | 'brokerName'
>;

export interface ProjectDocument {
  id: string;
  name: string;
  url: string;
}

/** A video link the admin added (YouTube, Vimeo, ...). */
export interface ProjectVideo {
  id: string;
  title: string;
  url: string;
  /** Set for YouTube links. */
  thumbnailUrl?: string;
}

export interface ProjectFile {
  id: string;
  title: string;
  fileType: string; // pdf, jpg, ...
  size: string; // e.g. "9.6MB"
  createdDate: string;
  url: string;
}

/** An offer or payment plan for the project; expired ones aren't sent. */
export interface ProjectScheme {
  id: string;
  title: string;
  description?: string;
  /** Last day, YYYY-MM-DD. */
  validUntil?: string;
  /** The leaflet, if there is one. */
  url?: string;
}

/** Project (Salesforce Project__c) with its brochure documents and files. */
export interface Project {
  id: string;
  name: string;
  location?: string;
  /** e.g. Residential, Commercial. */
  projectType?: string;
  description?: string;
  configurations?: string[];
  priceRange?: string;
  coverImageUrl?: string;
  /** Project logo the admin uploaded. */
  iconUrl?: string;
  videos: ProjectVideo[];
  documents: ProjectDocument[];
  files: ProjectFile[];
  photos: ProjectFile[];
  schemes: ProjectScheme[];
}

/** Counts cover only the logged-in broker's enquiries. */
export interface DashboardSummary {
  /** RERA application number, while the broker can't submit leads because RERA hasn't approved them yet. */
  reraPending?: string;
  /** Leads in Salesforce. The total shown also has the rejected ones. */
  totalEnquiries: number;
  /** Leads Ambuja Neotia didn't approve. */
  rejectedLeads: number;
  siteVisits: number;
  /** Visit confirmed, date still ahead (or not set). */
  visitsConfirmed: number;
  /** Visit confirmed or Qualified, and the site visit date has passed. */
  visitsDone: number;
  /** Qualified: Salesforce's converted status. */
  bookings: number;
  /** Booked: Opportunity stage Booked or Closed Won. */
  booked: number;
  /** Leads not converted yet, by Lead Status. */
  pipeline: { status: EnquiryStatus; count: number }[];
  /** Converted leads by Opportunity stage, in Salesforce's order; only stages something is in. */
  opportunityPipeline: { stage: string; count: number }[];
  /** Leads converted into Opportunities. */
  opportunities: number;
  recentEnquiries: Enquiry[];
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

/** One field of the registration form. Admins manage the form in the portal (Settings -> Account form). */
export interface AccountFormField {
  key: string;
  label: string;
  type: AccountFieldType;
  section: AccountSection;
  required: boolean;
  options: string[];
  placeholder?: string | null;
  defaultValue?: string | null;
  /** A number the broker can upload a document for. */
  document?: boolean;
}

export interface AccountForm {
  fields: AccountFormField[];
  sections: Record<AccountSection, string>;
}

/** A file picked for one of the registration form's numbers. */
export interface PickedDocument {
  uri: string;
  name: string;
  size?: number;
}

/** Registration values by form field key. */
export type RegistrationValues = Record<string, string>;

/** One filled-in account field, as the Profile tab lists it. */
export interface ProfileDetail {
  key: string;
  label: string;
  section: AccountSection;
  value: string;
}

export interface UserProfile {
  id: string;
  name: string;
  email: string;
  phone?: string;
  role: 'Sales' | 'Channel Partner';
  company?: string;
  reraNo?: string;
  pan?: string;
  gstin?: string;
  website?: string;
  /** Landline (Account.Phone); `phone` is the CP mobile. */
  landline?: string;
  cpAddress?: string;
  /** Set when the logged-in user is a broker; pre-fills enquiry creation. */
  brokerId?: string;
  /** Whether the broker has set a password (they can always log in with an emailed code). */
  hasPassword?: boolean;
  /** The account's details in the admin's account-form order; older backends don't send it. */
  details?: ProfileDetail[];
}

// ---------- Auth ----------

/** Where a registration stands while the broker can't log in yet. */
export type PendingStage = 'submitted' | 'approved';

/**
 * Result of looking up a mobile number in Salesforce before login.
 * Only `active` (approved and added in Salesforce) may request an OTP; until Salesforce's
 * project object reports the broker as added, the app shows approval pending.
 */
export type PartnerLookup =
  | { status: 'active' }
  | { status: 'not_found' }
  | { status: 'pending'; stage: PendingStage; accountName?: string }
  | { status: 'rejected'; reason?: string }
  | { status: 'inactive' };

/** A login code was sent by SMS or WhatsApp to the registered mobile, or by email to the registered address. */
export interface OtpRequestResult {
  channel: 'sms' | 'whatsapp' | 'email';
  /** Where it went, partly hidden: "+91 ******2345" or "co*****@abcbroker.in". */
  masked: string;
}

export interface Session {
  token: string;
  user: UserProfile;
}

export interface RegistrationResult {
  id: string;
  status: BrokerStatus;
}

export type BrokerageStatus = 'awaiting_amount' | 'awaiting_rate' | 'on_hold' | 'released' | 'cancelled';

/** Brokerage on a booking, in rupees, at the project's terms when it was booked. */
export interface Brokerage {
  leadId: string;
  customer?: string | null;
  projectId: string;
  projectName?: string | null;
  bookedAt: string;
  bookingAmount: number | null;
  brokeragePercent: number | null;
  /** The part withdrawable once booked; the rest opens once that has been paid. */
  withdrawablePercent: number | null;
  status: BrokerageStatus;
  /** Null until the booking has an amount and the project a brokerage %. */
  brokerage: number | null;
  withdrawable: number;
  onHold: number;
  holdReleasedAt?: string | null;
  cancelledAt?: string | null;
  /** This booking's withdrawals: each booking is withdrawn on its own. */
  balance?: WithdrawalBalance;
  /** On the lead's page: this booking's requests, newest first. */
  withdrawals?: Withdrawal[];
}

/** Rupees: withdrawable, asked for and not paid yet, paid, and what can still be asked for. */
export interface WithdrawalBalance {
  withdrawable: number;
  requested: number;
  paid: number;
  available: number;
}

/** acknowledged = approved, not paid yet. */
export type WithdrawalStatus = 'requested' | 'acknowledged' | 'paid' | 'cancelled' | 'rejected';

/** A request to be paid the brokerage on one booking. Ambuja Neotia approves it, then pays it, or rejects it with a reason. */
export interface Withdrawal {
  id: number;
  leadId: string;
  customer?: string | null;
  projectName?: string | null;
  amount: number;
  note?: string | null;
  status: WithdrawalStatus;
  billName?: string | null;
  /** Names of every attached file; billName is the first. */
  bills?: string[];
  createdAt: string;
  acknowledgedAt?: string | null;
  paidAt?: string | null;
  /** The transfer's UTR or reference. */
  reference?: string | null;
  cancelledAt?: string | null;
  rejectedAt?: string | null;
  rejectReason?: string | null;
}

export interface BrokerageSummary {
  bookings: number;
  totalBrokerage: number;
  withdrawable: number;
  onHold: number;
  pending: number;
  cancelled: number;
}

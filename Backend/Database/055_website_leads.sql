SET XACT_ABORT ON;
BEGIN TRANSACTION;
IF SCHEMA_ID('website_leads') IS NULL EXEC('CREATE SCHEMA website_leads');
IF OBJECT_ID('website_leads.company_access','U') IS NULL
BEGIN
 CREATE TABLE website_leads.company_access(
  company_id uniqueidentifier NOT NULL PRIMARY KEY REFERENCES auth.companies(id),
  enabled bit NOT NULL DEFAULT 0, updated_by uniqueidentifier NOT NULL REFERENCES auth.users(id),
  updated_at datetimeoffset NOT NULL DEFAULT SYSUTCDATETIME(), version rowversion NOT NULL);
 CREATE TABLE website_leads.sites(
  id bigint IDENTITY PRIMARY KEY, company_id uniqueidentifier NOT NULL REFERENCES auth.companies(id),
  name nvarchar(200) NOT NULL, origin varchar(512) NOT NULL,
  mailbox_id uniqueidentifier NOT NULL, enabled bit NOT NULL DEFAULT 0,
  created_by uniqueidentifier NOT NULL REFERENCES auth.users(id),
  created_at datetimeoffset NOT NULL DEFAULT SYSUTCDATETIME(), updated_at datetimeoffset NOT NULL DEFAULT SYSUTCDATETIME(),
  version rowversion NOT NULL,
  CONSTRAINT UQ_website_sites_company UNIQUE(company_id,id),
  CONSTRAINT UQ_website_sites_origin UNIQUE(company_id,origin),
  CONSTRAINT FK_website_sites_mailbox FOREIGN KEY(company_id,mailbox_id) REFERENCES app_config.mailpool_mailboxes(company_id,id));
 CREATE TABLE website_leads.site_keys(
  id uniqueidentifier NOT NULL PRIMARY KEY DEFAULT NEWID(), company_id uniqueidentifier NOT NULL,
  site_id bigint NOT NULL, secret_hash binary(32) NOT NULL,
  created_by uniqueidentifier NOT NULL REFERENCES auth.users(id), created_at datetimeoffset NOT NULL DEFAULT SYSUTCDATETIME(),
  revoked_at datetimeoffset NULL,
  CONSTRAINT FK_website_keys_site FOREIGN KEY(company_id,site_id) REFERENCES website_leads.sites(company_id,id));
 CREATE INDEX IX_website_keys_site ON website_leads.site_keys(company_id,site_id,revoked_at);
 CREATE TABLE website_leads.resources(
  id bigint IDENTITY PRIMARY KEY, company_id uniqueidentifier NOT NULL, site_id bigint NOT NULL,
  code varchar(100) NOT NULL, title nvarchar(200) NOT NULL, download_url nvarchar(2048) NOT NULL,
  subject nvarchar(200) NOT NULL, body nvarchar(max) NOT NULL, enabled bit NOT NULL DEFAULT 0,
  updated_at datetimeoffset NOT NULL DEFAULT SYSUTCDATETIME(), version rowversion NOT NULL,
  CONSTRAINT UQ_website_resource_company UNIQUE(company_id,site_id,id),
  CONSTRAINT UQ_website_resource_code UNIQUE(company_id,site_id,code),
  CONSTRAINT FK_website_resource_site FOREIGN KEY(company_id,site_id) REFERENCES website_leads.sites(company_id,id));
 CREATE TABLE website_leads.contacts(
  id bigint IDENTITY PRIMARY KEY, company_id uniqueidentifier NOT NULL REFERENCES auth.companies(id),
  email varchar(320) NOT NULL, normalized_email varchar(320) NOT NULL,
  first_requested_at datetimeoffset NOT NULL DEFAULT SYSUTCDATETIME(), last_requested_at datetimeoffset NOT NULL DEFAULT SYSUTCDATETIME(),
  CONSTRAINT UQ_website_contact_company UNIQUE(company_id,id),
  CONSTRAINT UQ_website_contact_email UNIQUE(company_id,normalized_email));
 CREATE TABLE website_leads.requests(
  id bigint IDENTITY PRIMARY KEY, company_id uniqueidentifier NOT NULL, site_id bigint NOT NULL,
  resource_id bigint NOT NULL, contact_id bigint NOT NULL, request_key uniqueidentifier NOT NULL,
  payload_hash binary(32) NOT NULL, email varchar(320) NOT NULL, resource_title nvarchar(200) NOT NULL,
  subject nvarchar(200) NOT NULL, body nvarchar(max) NOT NULL, download_url nvarchar(2048) NOT NULL,
  mailbox_id uniqueidentifier NOT NULL, sender_email varchar(320) NULL,
  utm_source nvarchar(100) NOT NULL DEFAULT '', utm_medium nvarchar(100) NOT NULL DEFAULT '', utm_campaign nvarchar(100) NOT NULL DEFAULT '',
  status varchar(24) NOT NULL DEFAULT 'queued', attempt_count smallint NOT NULL DEFAULT 0,
  next_attempt_at datetimeoffset NOT NULL DEFAULT SYSUTCDATETIME(), lease_token uniqueidentifier NULL, lease_until datetimeoffset NULL,
  send_started_at datetimeoffset NULL, sent_at datetimeoffset NULL, provider_message_id nvarchar(255) NULL,
  error_code varchar(80) NULL, created_at datetimeoffset NOT NULL DEFAULT SYSUTCDATETIME(), updated_at datetimeoffset NOT NULL DEFAULT SYSUTCDATETIME(), version rowversion NOT NULL,
  CONSTRAINT UQ_website_request_company UNIQUE(company_id,id),
  CONSTRAINT UQ_website_request_key UNIQUE(company_id,site_id,request_key),
  CONSTRAINT CK_website_request_status CHECK(status IN('queued','sending','sent','account_limit','blocked','failed','needs_review','cancelled')),
  CONSTRAINT CK_website_request_attempts CHECK(attempt_count BETWEEN 0 AND 5),
  CONSTRAINT FK_website_request_site FOREIGN KEY(company_id,site_id) REFERENCES website_leads.sites(company_id,id),
  CONSTRAINT FK_website_request_resource FOREIGN KEY(company_id,site_id,resource_id) REFERENCES website_leads.resources(company_id,site_id,id),
  CONSTRAINT FK_website_request_contact FOREIGN KEY(company_id,contact_id) REFERENCES website_leads.contacts(company_id,id),
  CONSTRAINT FK_website_request_mailbox FOREIGN KEY(company_id,mailbox_id) REFERENCES app_config.mailpool_mailboxes(company_id,id));
 CREATE INDEX IX_website_requests_list ON website_leads.requests(company_id,created_at DESC,id DESC) INCLUDE(status,email,resource_title,mailbox_id);
 CREATE INDEX IX_website_requests_due ON website_leads.requests(status,next_attempt_at,id) INCLUDE(company_id,lease_until);
 CREATE INDEX IX_website_requests_usage ON website_leads.requests(company_id,mailbox_id,status,sent_at) INCLUDE(lease_until,send_started_at);
 CREATE INDEX IX_website_requests_repeat ON website_leads.requests(company_id,site_id,contact_id,resource_id,created_at DESC);
 CREATE TABLE website_leads.delivery_attempts(
  id bigint IDENTITY PRIMARY KEY, company_id uniqueidentifier NOT NULL, request_id bigint NOT NULL,
  attempt_number smallint NOT NULL, mailbox_id uniqueidentifier NOT NULL, lease_token uniqueidentifier NOT NULL,
  started_at datetimeoffset NOT NULL DEFAULT SYSUTCDATETIME(), completed_at datetimeoffset NULL,
  result varchar(24) NOT NULL DEFAULT 'sending', error_code varchar(80) NULL, provider_message_id nvarchar(255) NULL,
  CONSTRAINT UQ_website_attempt UNIQUE(company_id,request_id,attempt_number),
  CONSTRAINT FK_website_attempt_request FOREIGN KEY(company_id,request_id) REFERENCES website_leads.requests(company_id,id),
  CONSTRAINT FK_website_attempt_mailbox FOREIGN KEY(company_id,mailbox_id) REFERENCES app_config.mailpool_mailboxes(company_id,id));
END;
IF NOT EXISTS(SELECT 1 FROM auth.modules WHERE code='website_leads')
 INSERT auth.modules(code,name,sort_order) VALUES('website_leads','Website Leads',4);
IF NOT EXISTS(SELECT 1 FROM auth.permissions WHERE code='website_leads.read')
 INSERT auth.permissions(code,name,description) VALUES('website_leads.read','View website leads','View company website requests'),('website_leads.manage','Manage website leads','Configure websites and retry resource requests');
IF NOT EXISTS(SELECT 1 FROM auth.role_permissions WHERE role='company_admin' AND permission_code='website_leads.manage')
 INSERT auth.role_permissions(role,permission_code) VALUES('company_admin','website_leads.read'),('company_admin','website_leads.manage');
IF NOT EXISTS(SELECT 1 FROM auth.role_permissions WHERE role='agent' AND permission_code='website_leads.read')
 INSERT auth.role_permissions(role,permission_code) VALUES('agent','website_leads.read'),('manager','website_leads.read'),('viewer','website_leads.read');
COMMIT TRANSACTION;
EXEC('CREATE OR ALTER VIEW website_leads.email_usage AS
 SELECT m.company_id,e.mailbox_id,m.enrollment_id,m.campaign_id,m.status,m.sent_at,m.lease_until,m.updated_at
 FROM lead_management.campaign_messages m JOIN lead_management.campaign_enrollments e
 ON e.company_id=m.company_id AND e.campaign_id=m.campaign_id AND e.id=m.enrollment_id
 UNION ALL
 SELECT company_id,mailbox_id,NULL,NULL,
 CASE WHEN status=''sending'' THEN ''processing'' ELSE ''sent'' END,
 CASE WHEN status=''needs_review'' THEN send_started_at ELSE sent_at END,
 lease_until,updated_at FROM website_leads.requests WHERE status IN(''sending'',''sent'',''needs_review'')');

import abos from './abos.json';
import app from './app.json';
import auth from './auth.json';
import commissioning from './commissioning.json';
import common from './common.json';
import configuration from './configuration.json';
import delivery_stations from './delivery_stations.json';
import delivery from './delivery.json';
import members from './members.json';
import nav from './nav.json';
import placeholder from './placeholder.json';
import resellers from './resellers.json';
import staff from './staff.json';
import table from './table.json';
import warehouse from './warehouse.json';
import explainers from './explainers.json';
import download from './download.json';
import tooltip from './tooltip.json';
import validation from './validation.json';
import tenant from './tenant.json';
import settings from './settings.json';
import cultivation from './cultivation.json';
import economics from './economics.json';
import email_config from './email_config.json';
import email_templates from './email_templates.json';
import email_matrix from './email_matrix.json';
import gdpr from './gdpr.json';
import consent from './consent.json';
import privacy from './privacy.json';
import sepa from './sepa.json';
import profile from './profile.json';
import customer from './customer.json';
import users from './users.json';
import import_shares from './import_shares.json';
import errors from './errors.json';
import csv_upload from './csv_upload.json';
import job_progress from './job_progress.json';
import logging from './logging.json';
import about from './about.json';
import statistics from './statistics.json';
import impressum from './impressum.json';
import platform from './platform.json';
import button_library from './button_library.json';
import support from './support.json';
import onboarding from './onboarding.json';
import { DEFAULT_TERMS } from '../../terms';

export default {
  about,
  button_library,
  support,
  statistics,
  errors,
  economics,
  email_config,
  email_templates,
  email_matrix,
  tooltip,
  download,
  explainers,
  abos,
  app,
  auth,
  commissioning,
  cultivation,
  common,
  configuration,
  delivery,
  delivery_stations,
  members,
  nav,
  placeholder,
  resellers,
  staff,
  table,
  warehouse,
  validation,
  tenant,
  settings,
  gdpr,
  consent,
  privacy,
  sepa,
  profile,
  customer,
  users,
  import_shares,
  csv_upload,
  onboarding,
  job_progress,
  logging,
  impressum,
  platform,
  // The farm's words for its stations, share types and sizes (``terms.ts``);
  // ``useFarmTerms`` swaps in the ones the farm picked.
  terms: DEFAULT_TERMS,
};

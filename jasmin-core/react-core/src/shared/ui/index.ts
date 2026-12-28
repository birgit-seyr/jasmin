export { default as ToolTipIcon } from './ToolTipIcon';
export { default as ExplainerText } from './ExplainerText';
export { default as SepaMandateStatusTag } from './SepaMandateStatusTag';
export { default as StatusTag } from './StatusTag';
export type { StatusTagState } from './StatusTag';
export { default as BulkActionButton } from './BulkActionButton';
export { default as IconActionButton } from './IconActionButton';
export { default as OpenRecordButton } from './OpenRecordButton';
export { default as PastWarningMessage } from './PastWarningMessage';
export { default as DateRangeStatusLegend } from './DateRangeStatusLegend';
export { default as AutoSaveIndicator } from './AutoSaveIndicator';
export { default as HideInactiveSwitch } from './HideInactiveSwitch';
export { default as LabeledSwitch } from './LabeledSwitch';
export { default as LanguageSwitcher } from './LanguageSwitcher';
export { default as DisabledReasonTooltip } from './DisabledReasonTooltip';
export { ViewDetailsButton } from './ViewDetailsButton';
export { default as MobileStack } from './MobileStack';
export { default as DiffCell } from './DiffCell';
export { default as SummaryStatsCard } from './SummaryStatsCard';
export type { SummaryStat } from './SummaryStatsCard';
export { default as ComingSoon } from './ComingSoon';
export { default as EmptyHint } from './EmptyHint';
export { default as ClickableTag } from './ClickableTag';
export { default as ViewToggle } from './ViewToggle';
export { default as LoadingState } from './LoadingState';
export { default as LoadFailedAlert } from './LoadFailedAlert';
export { default as PageHeader } from './PageHeader';
export { default as TenantHeaderLogo } from './TenantHeaderLogo';
export { default as ProfileHeader } from './ProfileHeader';
export type { ProfileHeaderFact } from './ProfileHeader';
export { default as CheckboxMultiSelectList } from './CheckboxMultiSelectList';
export {
  default as PictureUploadField,
  RASTER_PICTURE_ACCEPT,
} from './PictureUploadField';
export { usePictureUpload } from './usePictureUpload';
// StatsAreaChart and StatsBarChart are imported by their own path, never from
// here: Rolldown loads every module this barrel re-exports with each chunk that
// imports it, so they would put recharts (~170 kB gzip) on the app shell.
export {
  StatusButton,
  LinkButton,
} from './ButtonLibrary';
// Lazy wrapper — the real component (and its ~45 kB Leaflet payload) loads in
// its own async chunk on first render. The type re-export is erased at build
// time, so it doesn't pull Leaflet onto the boot path.
export { default as DeliveryStationMap } from './DeliveryStationMapLazy';
export type { DeliveryStationMapMarker } from './DeliveryStationMap';
// Drag-and-drop grid primitives (palette chips → 2-D cells), shared by the
// delivery-tours planner and the staff weekly plan.
export * from './dnd';

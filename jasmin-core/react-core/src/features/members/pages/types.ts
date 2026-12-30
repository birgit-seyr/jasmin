import type { LinkedUserInfo } from "@hooks/modals/useUserInfoModal";
import type { Member } from "@shared/api/generated/models";
import type { TableRecord } from "@shared/tables/BasicEditableTable/types";

/**
 * Shape of a Member row as it flows through the member-admin EditableTables
 * and the confirm/reject modals: the full generated ``Member`` read shape
 * (every field optional — the placeholder ``key === -1`` add-row is mostly
 * empty until the office types into it) plus the table-only ``key``.
 *
 * ``linked_user_info`` is narrowed on top of ``Partial<Member>``: the schema
 * models it as an untyped JSON blob, and the user-status column and
 * ``UserInfoModal`` read the shared ``LinkedUserInfo`` shape.
 * ``email_has_login_of_other_member`` is only on the answer to a create.
 */
export type MemberRecord = TableRecord &
  Partial<Member> & {
    linked_user_info?: LinkedUserInfo | null;
    email_has_login_of_other_member?: boolean;
  };

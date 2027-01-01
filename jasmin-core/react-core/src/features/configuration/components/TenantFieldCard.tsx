import { Card, Input, Typography } from "antd";
import { useTenantTextField } from "@features/configuration/hooks/useTenantTextField";

const { Text } = Typography;

interface TenantFieldCardProps {
  field: "uid" | "email_for_orders";
  label: string;
  description: string;
}

/**
 * One of the farm's own details printed on its documents. It is a column of
 * the tenant, not one of the settings the page saves, so it saves itself once
 * it is left, and only when it changed.
 */
export default function TenantFieldCard({
  field,
  label,
  description,
}: TenantFieldCardProps) {
  const { draft, setDraft, save } = useTenantTextField(field);

  return (
    <Card
      title={label}
      className="settings-card-header page-narrow"
      styles={{ body: { padding: "16px" } }}
    >
      <div className="settings-item">
        <Input
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          onBlur={() => save(draft)}
          onPressEnter={() => save(draft)}
          maxLength={field === "uid" ? 20 : undefined}
          aria-label={label}
        />
        <Text type="secondary" className="text-12">
          {description}
        </Text>
      </div>
    </Card>
  );
}

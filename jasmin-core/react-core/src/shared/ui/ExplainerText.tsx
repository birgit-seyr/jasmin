import type { CSSProperties, ReactNode } from "react";
import { Typography } from "antd";
import { useTranslation } from "react-i18next";

import { ExplanationIcon } from "@shared/icons";

const { Text } = Typography;

interface ExplainerTextProps {
  children: ReactNode;
  style?: CSSProperties;
  maxWidth?: string;
  marginTop?: string;
}

/** Whether a body says nothing: no node, or only blank text. An explainer whose
 *  locale text is still an empty string is such a body. */
function isBlank(node: ReactNode): boolean {
  if (node == null || typeof node === "boolean") return true;
  if (typeof node === "string") return node.trim() === "";
  if (Array.isArray(node)) return node.every(isBlank);
  return false;
}

/** A soft panel headed "Info" that explains a page or one of its sections;
 *  nothing at all when there is no text to explain it with. */
export default function ExplainerText({
  children,
  style = {},
  maxWidth = "40em",
  marginTop = "2em",
}: ExplainerTextProps) {
  const { t } = useTranslation();

  if (isBlank(children)) return null;

  return (
    <div className="explainer-text" style={{ maxWidth, marginTop, ...style }}>
      <div className="explainer-text__header">
        <ExplanationIcon className="explainer-text__icon" />
        <Text strong className="explainer-text__title">
          {t("common.info")}
        </Text>
      </div>
      <Text type="secondary" className="explainer-text__body">
        {children}
      </Text>
    </div>
  );
}

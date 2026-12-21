import { Tag } from "antd";
import type { TagProps } from "antd";
import type { ReactNode } from "react";

interface ClickableTagProps {
  children: ReactNode;
  onClick: () => void;
  color?: TagProps["color"];
  className?: string;
}

/**
 * A tag that acts as a button: AntD's `Tag` is a plain span, so it gets the
 * button role, a tab stop and Enter/Space here for keyboard and screen-reader
 * users.
 */
export default function ClickableTag({ children, onClick, color, className }: ClickableTagProps) {
  return (
    <Tag
      role="button"
      tabIndex={0}
      color={color}
      className={className ? `clickable-tag ${className}` : "clickable-tag"}
      onClick={onClick}
      onKeyDown={(event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          onClick();
        }
      }}
    >
      {children}
    </Tag>
  );
}

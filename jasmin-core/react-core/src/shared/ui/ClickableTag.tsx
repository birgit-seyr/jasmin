import { Tag } from "antd";
import type { TagProps } from "antd";
import type { ReactNode } from "react";

interface ClickableTagProps {
  children: ReactNode;
  onClick: () => void;
  color?: TagProps["color"];
  className?: string;
  /** Set for a tag that toggles a filter: whether it is the selected one. */
  pressed?: boolean;
}

/**
 * A tag that acts as a button: AntD's `Tag` is a plain span, so it gets the
 * button role, a tab stop and Enter/Space here for keyboard and screen-reader
 * users. ``pressed`` tells them which tag of a filter is selected, which the
 * colour alone doesn't.
 */
export default function ClickableTag({
  children,
  onClick,
  color,
  className,
  pressed,
}: ClickableTagProps) {
  return (
    <Tag
      role="button"
      tabIndex={0}
      aria-pressed={pressed}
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

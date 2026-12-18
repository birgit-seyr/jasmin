import { type Editor, useEditorState } from "@tiptap/react";
import { Button, Input, Popover, Select, Space, Typography } from "antd";
import { type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  BackgroundColorIcon,
  BoldIcon,
  BulletListIcon,
  ClearFormattingIcon,
  ItalicIcon,
  LinkIcon,
  NumberedListIcon,
  StrikeIcon,
  TextColorIcon,
  UnderlineIcon,
} from "@shared/icons";

import { ANY_SCHEME, isAllowedLink } from "./storedHtml";

// The colours text and background can take, named for screen readers. They
// are written into the stored HTML as they are, so they stay the same in light
// and dark mode.
const PALETTE = [
  { color: "#000000", name: "black" },
  { color: "#e60000", name: "red" },
  { color: "#ff9900", name: "orange" },
  { color: "#ffff00", name: "yellow" },
  { color: "#008a00", name: "green" },
  { color: "#0066cc", name: "blue" },
  { color: "#9933ff", name: "purple" },
  { color: "#ffffff", name: "white" },
  { color: "#facccc", name: "light_red" },
  { color: "#ffebcc", name: "light_orange" },
  { color: "#ffffcc", name: "light_yellow" },
  { color: "#cce8cc", name: "light_green" },
  { color: "#cce0f5", name: "light_blue" },
  { color: "#ebd6ff", name: "light_purple" },
];

/** A typed address as a link target: an email address gets ``mailto:``,
 *  anything else without a scheme ``https://``. */
function linkTarget(address: string): string {
  if (ANY_SCHEME.test(address)) return address;
  return address.includes("@") ? `mailto:${address}` : `https://${address}`;
}

// A toolbar control keeps the editor's selection: pressing it doesn't move
// the focus away from the text.
const keepSelection = (event: React.MouseEvent) => event.preventDefault();

interface ToggleButtonProps {
  label: string;
  icon: ReactNode;
  active: boolean;
  onClick: () => void;
}

function ToggleButton({ label, icon, active, onClick }: ToggleButtonProps) {
  return (
    <Button
      size="small"
      type="text"
      icon={icon}
      aria-label={label}
      aria-pressed={active}
      className={active ? "rich-text-toolbar-active" : undefined}
      onMouseDown={keepSelection}
      onClick={onClick}
    />
  );
}

interface ColorControlProps {
  label: string;
  icon: ReactNode;
  value: string | null;
  onPick: (color: string) => void;
  onRemove: () => void;
}

function ColorControl({ label, icon, value, onPick, onRemove }: ColorControlProps) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  return (
    <Popover
      open={open}
      onOpenChange={setOpen}
      trigger="click"
      content={
        <div className="rich-text-color-panel">
          <div className="rich-text-swatches" role="group" aria-label={label}>
            {PALETTE.map(({ color, name }) => (
              <button
                key={color}
                type="button"
                className="rich-text-swatch"
                aria-label={t(`common.rich_text.color.${name}`)}
                aria-pressed={value === color}
                onMouseDown={keepSelection}
                onClick={() => {
                  onPick(color);
                  setOpen(false);
                }}
              >
                {/* Drawn in the colour it writes, the same in both themes. */}
                <svg viewBox="0 0 16 16" aria-hidden="true">
                  <rect width="16" height="16" rx="3" fill={color} />
                </svg>
              </button>
            ))}
          </div>
          <Button
            size="small"
            onMouseDown={keepSelection}
            onClick={() => {
              onRemove();
              setOpen(false);
            }}
          >
            {t("common.rich_text.remove_color")}
          </Button>
        </div>
      }
    >
      <Button
        size="small"
        type="text"
        icon={icon}
        aria-label={label}
        className={value ? "rich-text-toolbar-active" : undefined}
        onMouseDown={keepSelection}
      />
    </Popover>
  );
}

function LinkControl({ editor, active }: { editor: Editor; active: boolean }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [address, setAddress] = useState("");
  const [invalid, setInvalid] = useState(false);

  const changeOpen = (next: boolean) => {
    if (next) {
      setAddress((editor.getAttributes("link").href as string | undefined) ?? "");
      setInvalid(false);
    }
    setOpen(next);
  };

  const removeLink = () => {
    editor.chain().focus().extendMarkRange("link").unsetLink().run();
    setOpen(false);
  };

  const applyLink = () => {
    const typed = address.trim();
    if (!typed) {
      removeLink();
      return;
    }
    const href = linkTarget(typed);
    if (!isAllowedLink(href)) {
      setInvalid(true);
      return;
    }
    const chain = editor.chain().focus().extendMarkRange("link");
    if (editor.state.selection.empty && !active) {
      chain
        .insertContent({ type: "text", text: typed, marks: [{ type: "link", attrs: { href } }] })
        .run();
    } else {
      chain.setLink({ href }).run();
    }
    setOpen(false);
  };

  return (
    <Popover
      open={open}
      onOpenChange={changeOpen}
      trigger="click"
      content={
        <div className="rich-text-link-panel">
          <Space.Compact block>
            <Input
              size="small"
              autoComplete="off"
              aria-label={t("common.rich_text.link_address")}
              placeholder="https://"
              status={invalid ? "error" : undefined}
              value={address}
              onChange={(event) => {
                setAddress(event.target.value);
                setInvalid(false);
              }}
              onPressEnter={applyLink}
            />
            <Button size="small" type="primary" onClick={applyLink}>
              {t("common.rich_text.apply_link")}
            </Button>
          </Space.Compact>
          {invalid && (
            <Typography.Text type="danger" className="text-12">
              {t("common.rich_text.invalid_link")}
            </Typography.Text>
          )}
          {active && (
            <Button size="small" onClick={removeLink}>
              {t("common.rich_text.remove_link")}
            </Button>
          )}
        </div>
      }
    >
      <Button
        size="small"
        type="text"
        icon={<LinkIcon />}
        aria-label={t("common.rich_text.link")}
        aria-pressed={active}
        className={active ? "rich-text-toolbar-active" : undefined}
        onMouseDown={keepSelection}
      />
    </Popover>
  );
}

type HeadingLevel = 0 | 1 | 2 | 3;

export default function RichTextToolbar({
  editor,
  strike,
}: {
  editor: Editor;
  strike: boolean;
}) {
  const { t } = useTranslation();
  const state = useEditorState({
    editor,
    selector: ({ editor: current }) => {
      const textStyle = current.getAttributes("textStyle");
      return {
        heading: ([1, 2, 3] as const).find((level) =>
          current.isActive("heading", { level }),
        ) ?? (0 as HeadingLevel),
        bold: current.isActive("bold"),
        italic: current.isActive("italic"),
        underline: current.isActive("underline"),
        strike: current.isActive("strike"),
        orderedList: current.isActive("orderedList"),
        bulletList: current.isActive("bulletList"),
        link: current.isActive("link"),
        color: (textStyle.color as string | undefined) ?? null,
        backgroundColor: (textStyle.backgroundColor as string | undefined) ?? null,
      };
    },
  });
  const chain = () => editor.chain().focus();

  return (
    <div
      className="rich-text-toolbar"
      role="toolbar"
      aria-label={t("common.rich_text.toolbar")}
    >
      <Select<HeadingLevel>
        size="small"
        className="rich-text-heading-select"
        popupMatchSelectWidth={false}
        aria-label={t("common.rich_text.text_style")}
        value={state.heading}
        onChange={(level) => {
          if (level === 0) chain().setParagraph().run();
          else chain().setHeading({ level }).run();
        }}
        options={[
          { value: 0, label: t("common.rich_text.paragraph") },
          { value: 1, label: t("common.rich_text.heading_1") },
          { value: 2, label: t("common.rich_text.heading_2") },
          { value: 3, label: t("common.rich_text.heading_3") },
        ]}
      />
      <span className="rich-text-toolbar-group">
        <ToggleButton
          label={t("common.rich_text.bold")}
          icon={<BoldIcon />}
          active={state.bold}
          onClick={() => chain().toggleBold().run()}
        />
        <ToggleButton
          label={t("common.rich_text.italic")}
          icon={<ItalicIcon />}
          active={state.italic}
          onClick={() => chain().toggleItalic().run()}
        />
        <ToggleButton
          label={t("common.rich_text.underline")}
          icon={<UnderlineIcon />}
          active={state.underline}
          onClick={() => chain().toggleUnderline().run()}
        />
        {strike && (
          <ToggleButton
            label={t("common.rich_text.strike")}
            icon={<StrikeIcon />}
            active={state.strike}
            onClick={() => chain().toggleStrike().run()}
          />
        )}
      </span>
      <span className="rich-text-toolbar-group">
        <ToggleButton
          label={t("common.rich_text.ordered_list")}
          icon={<NumberedListIcon />}
          active={state.orderedList}
          onClick={() => chain().toggleOrderedList().run()}
        />
        <ToggleButton
          label={t("common.rich_text.bullet_list")}
          icon={<BulletListIcon />}
          active={state.bulletList}
          onClick={() => chain().toggleBulletList().run()}
        />
      </span>
      <span className="rich-text-toolbar-group">
        <ColorControl
          label={t("common.rich_text.text_color")}
          icon={<TextColorIcon />}
          value={state.color}
          onPick={(color) => chain().setColor(color).run()}
          onRemove={() => chain().unsetColor().run()}
        />
        <ColorControl
          label={t("common.rich_text.background_color")}
          icon={<BackgroundColorIcon />}
          value={state.backgroundColor}
          onPick={(color) => chain().setBackgroundColor(color).run()}
          onRemove={() => chain().unsetBackgroundColor().run()}
        />
      </span>
      <span className="rich-text-toolbar-group">
        <LinkControl editor={editor} active={state.link} />
        <Button
          size="small"
          type="text"
          icon={<ClearFormattingIcon />}
          aria-label={t("common.rich_text.clear_formatting")}
          onMouseDown={keepSelection}
          onClick={() => chain().unsetAllMarks().clearNodes().run()}
        />
      </span>
    </div>
  );
}

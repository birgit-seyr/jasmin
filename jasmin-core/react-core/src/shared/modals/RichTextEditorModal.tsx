import { Alert, Button, Modal, Space } from "antd";
import DOMPurify from "dompurify";
import { useCallback, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import RichTextEditor from "@shared/richText/RichTextEditor";

// DOMParser parses into a document of its own, which has no browsing context:
// nothing in the HTML loads or runs. An element of the page's document is not
// inert even while detached, so an <img onerror> in it fires.
const htmlToPlainText = (html: string): string =>
  new DOMParser().parseFromString(html, "text/html").body.textContent;

const getPlainTextLength = (html: string): number =>
  htmlToPlainText(html).length;

// A line ends with a paragraph, a heading, a list item or a line break, and a
// nested list starts a new one, so every list item is a line of its own as
// the PDFs print it.
const LINE_END = /<\/(?:p|h[1-6]|li)>|<(?:ol|ul)\b[^>]*>|<br\s*\/?>/gi;

const lineLengths = (html: string): number[] =>
  html.split(LINE_END).map((line) => htmlToPlainText(line).trim().length);

const countLines = (html: string): number =>
  lineLengths(html).filter((length) => length > 0).length;

const getMaxCharsPerLine = (html: string): number =>
  Math.max(...lineLengths(html), 0);

interface ValidationState {
  lines: number;
  chars: number;
  maxLineLength?: number;
  valid: boolean;
  warnings: string[];
}

interface RichTextEditorModalProps {
  visible: boolean;
  onClose: () => void;
  value?: string;
  /** The editor closes once this resolves and stays open with the text when
   *  it rejects; the caller reports the failure. */
  onSave: (content: string) => void | Promise<void>;
  title?: string;
  /** Pin above a parent modal when opened from inside one (sibling modals
   *  don't get AntD's nesting auto-lift). Pass 1100 from a modal call site. */
  zIndex?: number;
  placeholder?: string;
  maxLines?: number | null;
  maxCharacters?: number | null;
  maxCharsPerLine?: number | null;
  warningLines?: number | null;
  warningCharacters?: number | null;
  warningCharsPerLine?: number | null;
}

export default function RichTextEditorModal({
  visible,
  onClose,
  value,
  onSave,
  title,
  zIndex,
  placeholder,
  maxLines = null,
  maxCharacters = null,
  maxCharsPerLine = null,
  warningLines = null,
  warningCharacters = null,
  warningCharsPerLine = null,
}: RichTextEditorModalProps) {
  const { t } = useTranslation();
  // Stored HTML is free text from the API, so the counters start from
  // sanitized HTML (the editor sanitizes what it loads itself). What the
  // editor emits is its own HTML and is passed back as it is.
  const storedHtml = useMemo(() => DOMPurify.sanitize(value || ""), [value]);
  // The caller (SettingsPage) gives this component a fresh React
  // ``key`` on every open, so ``useState(storedHtml)`` initialises
  // with the value just passed in. No need for any session-tracking
  // inside the modal — the parent's key bump handles the mount story.
  const [content, setContent] = useState(storedHtml);
  const [saving, setSaving] = useState(false);
  // Opening the editor, or a new value while it is open, starts it over from
  // the stored text.
  const [shown, setShown] = useState({ visible, storedHtml });
  if (visible !== shown.visible || storedHtml !== shown.storedHtml) {
    setShown({ visible, storedHtml });
    if (visible) setContent(storedHtml);
  }

  const validateContent = useCallback((html: string): ValidationState => {
    const lines = countLines(html);
    const chars = getPlainTextLength(html);
    const maxLineLength = getMaxCharsPerLine(html);
    const warnings: string[] = [];
    let valid = true;

    if (maxLines && lines > maxLines) {
      warnings.push(
        t("validation.too_many_lines", {
          maxLines,
          lines,
          defaultValue: `Text exceeds ${maxLines} line(s). Current: ${lines}`,
        }),
      );
      valid = false;
    } else if (warningLines && lines >= warningLines) {
      warnings.push(
        t("validation.approaching_line_limit", {
          lines,
          maxLines,
          defaultValue: `Approaching line limit (${lines}/${maxLines})`,
        }),
      );
    }

    if (maxCharacters && chars > maxCharacters) {
      warnings.push(
        t("validation.too_many_characters", {
          maxCharacters,
          chars,
          defaultValue: `Text exceeds ${maxCharacters} characters. Current: ${chars}`,
        }),
      );
      valid = false;
    } else if (warningCharacters && chars >= warningCharacters) {
      warnings.push(
        t("validation.approaching_char_limit", {
          chars,
          maxCharacters,
          defaultValue: `Approaching character limit (${chars}/${maxCharacters})`,
        }),
      );
    }

    if (maxCharsPerLine && maxLineLength > maxCharsPerLine) {
      warnings.push(
        t("validation.line_too_long", {
          maxCharsPerLine,
          maxLineLength,
          defaultValue: `One line exceeds ${maxCharsPerLine} characters. Longest line: ${maxLineLength}`,
        }),
      );
      valid = false;
    } else if (warningCharsPerLine && maxLineLength >= warningCharsPerLine) {
      warnings.push(
        t("validation.line_approaching_limit", {
          maxLineLength,
          maxCharsPerLine,
          defaultValue: `One line approaching ${maxCharsPerLine} character limit (${maxLineLength}/${maxCharsPerLine})`,
        }),
      );
    }

    return { lines, chars, maxLineLength, valid, warnings };
  }, [
    t,
    maxLines,
    warningLines,
    maxCharacters,
    warningCharacters,
    maxCharsPerLine,
    warningCharsPerLine,
  ]);

  const validation = useMemo(
    () => validateContent(content),
    [validateContent, content],
  );

  const handleSave = async () => {
    setSaving(true);
    try {
      await onSave(content);
      onClose();
    } catch {
      // The caller has reported the failure; the text stays for another try.
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      title={title || t("common.edit_description")}
      open={visible}
      onCancel={onClose}
      width={800}
      zIndex={zIndex}
      footer={
        <Space>
          <Button onClick={onClose}>{t("common.cancel")}</Button>
          <Button
            type="primary"
            onClick={handleSave}
            loading={saving}
            disabled={!validation.valid}
          >
            {t("common.save")}
          </Button>
        </Space>
      }
    >
      <div className="rich-text-editor-body">
        {validation.warnings.length > 0 && (
          <Alert
            message={
              validation.valid
                ? t("common.warning")
                : t("common.error")
            }
            description={
              <ul className="m-0 pl-20 text-12">
                {validation.warnings.map((warning, idx) => (
                  <li key={idx}>{warning}</li>
                ))}
              </ul>
            }
            type={validation.valid ? "warning" : "error"}
            showIcon
            banner
            className="rich-text-editor-warnings"
          />
        )}

        <div className="mb-8 text-12 color-text-secondary">
          {maxLines && (
            <span className="rich-text-editor-counter">
              {t("common.lines")}: {validation.lines}
              {maxLines && ` / ${maxLines}`}
            </span>
          )}
          {maxCharacters && (
            <span className="rich-text-editor-counter">
              {t("common.characters")}: {validation.chars}
              {maxCharacters && ` / ${maxCharacters}`}
            </span>
          )}
          {maxCharsPerLine && (
            <span>
              {t("common.longest_line")}:{" "}
              {validation.maxLineLength}
              {maxCharsPerLine && ` / ${maxCharsPerLine}`}
            </span>
          )}
        </div>
        <RichTextEditor
          value={content}
          onChange={setContent}
          strike
          placeholder={placeholder || t("common.enter_description")}
          ariaLabel={title || t("common.edit_description")}
        />
      </div>
    </Modal>
  );
}

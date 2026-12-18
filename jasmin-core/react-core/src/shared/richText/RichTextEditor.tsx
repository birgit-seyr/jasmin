import { type Editor, EditorContent, Extension, Node, useEditor } from "@tiptap/react";
import { BackgroundColor, Color, TextStyle } from "@tiptap/extension-text-style";
import { Placeholder } from "@tiptap/extensions";
import StarterKit from "@tiptap/starter-kit";
import DOMPurify from "dompurify";
import { type MutableRefObject, useEffect, useMemo, useRef, useState } from "react";

import RichTextToolbar from "./RichTextToolbar";
import { fromEditorHtml, isAllowedLink, toEditorHtml } from "./storedHtml";
import { TemplateVariable } from "./templateVariables";

// The email subject: one paragraph, and Enter starts no other.
const SingleLineDocument = Node.create({
  name: "doc",
  topNode: true,
  content: "paragraph",
});
const SwallowEnter = Extension.create({
  name: "swallowEnter",
  addKeyboardShortcuts: () => ({
    Enter: () => true,
    "Shift-Enter": () => true,
    "Mod-Enter": () => true,
  }),
});

interface ExtensionOptions {
  strike: boolean;
  variables: boolean;
  singleLine: boolean;
  placeholder?: string;
}

// Only what the backend's rich-text allowlist keeps: no blockquote, code or
// rule, and background colour as a span style, not as a <mark>.
function buildExtensions({
  strike,
  variables,
  singleLine,
  placeholder,
}: ExtensionOptions) {
  const extensions = [
    Placeholder.configure({ placeholder: placeholder ?? "" }),
    ...(variables ? [TemplateVariable] : []),
  ];
  if (singleLine) {
    return [
      ...extensions,
      SingleLineDocument,
      SwallowEnter,
      StarterKit.configure({
        document: false,
        blockquote: false,
        bold: false,
        bulletList: false,
        code: false,
        codeBlock: false,
        dropcursor: false,
        gapcursor: false,
        hardBreak: false,
        heading: false,
        horizontalRule: false,
        italic: false,
        link: false,
        listItem: false,
        listKeymap: false,
        orderedList: false,
        strike: false,
        trailingNode: false,
        underline: false,
      }),
    ];
  }
  return [
    ...extensions,
    StarterKit.configure({
      blockquote: false,
      code: false,
      codeBlock: false,
      horizontalRule: false,
      trailingNode: false,
      heading: { levels: [1, 2, 3] },
      strike: strike ? {} : false,
      link: {
        openOnClick: false,
        defaultProtocol: "https",
        isAllowedUri: (url) => isAllowedLink(url),
        // The backend keeps only ``href`` on a link.
        HTMLAttributes: { target: null, rel: null },
      },
    }),
    TextStyle,
    Color,
    BackgroundColor,
  ];
}

interface RichTextEditorProps {
  value?: string;
  onChange?: (html: string) => void;
  onFocus?: () => void;
  placeholder?: string;
  /** The accessible name of the text field. */
  ariaLabel?: string;
  /** Offer strikethrough. */
  strike?: boolean;
  /** Read template variable chips (``tplVar``) in the text. */
  variables?: boolean;
  /** One line without formatting, where Enter does nothing. */
  singleLine?: boolean;
  readOnly?: boolean;
  /** Set to the editor while it is mounted, e.g. to insert at the cursor. */
  editorRef?: MutableRefObject<Editor | null>;
  className?: string;
}

/**
 * The rich-text editor: a toolbar over the text, or a single line. ``value``
 * and ``onChange`` carry stored HTML, so it works as an AntD form control.
 * Extensions are fixed when the editor mounts.
 */
export default function RichTextEditor({
  value = "",
  onChange,
  onFocus,
  placeholder,
  ariaLabel,
  strike = false,
  variables = false,
  singleLine = false,
  readOnly = false,
  editorRef,
  className,
}: RichTextEditorProps) {
  // The HTML last loaded into the editor or written by it.
  const editorHtml = useRef(value);
  const [content] = useState(() => toEditorHtml(value));
  const [extensions] = useState(() =>
    buildExtensions({ strike, variables, singleLine, placeholder }),
  );
  const editorProps = useMemo(
    () => ({
      attributes: {
        class: "rich-text-editor-content",
        role: "textbox",
        "aria-multiline": singleLine ? "false" : "true",
        ...(ariaLabel ? { "aria-label": ariaLabel } : {}),
        ...(readOnly ? { "aria-readonly": "true" } : {}),
      },
      // ProseMirror parses a paste in a document of its own, where nothing
      // runs; sanitizing first keeps a hostile paste's attributes out of the
      // text it builds.
      transformPastedHTML: (html: string) => DOMPurify.sanitize(html),
    }),
    [ariaLabel, readOnly, singleLine],
  );

  const editor = useEditor({
    extensions,
    content,
    editable: !readOnly,
    editorProps,
    onUpdate: ({ editor: updated }) => {
      const html = fromEditorHtml(updated.getHTML());
      editorHtml.current = html;
      onChange?.(html);
    },
    onFocus: () => onFocus?.(),
  });

  useEffect(() => {
    if (value === editorHtml.current) return;
    editorHtml.current = value;
    editor.commands.setContent(toEditorHtml(value), { emitUpdate: false });
  }, [editor, value]);

  useEffect(() => {
    if (!editorRef) return;
    editorRef.current = editor;
    return () => {
      editorRef.current = null;
    };
  }, [editor, editorRef]);

  const classNames = ["rich-text-editor"];
  if (singleLine) classNames.push("rich-text-editor--single-line");
  if (readOnly) classNames.push("rich-text-editor--read-only");
  if (className) classNames.push(className);

  return (
    <div className={classNames.join(" ")}>
      {!singleLine && !readOnly && (
        <RichTextToolbar editor={editor} strike={strike} />
      )}
      <EditorContent editor={editor} />
    </div>
  );
}

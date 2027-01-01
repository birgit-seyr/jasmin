import { captureReactException } from "@sentry/react";
import { Component, type ErrorInfo, type ReactNode } from "react";
import { Button, Typography } from "antd";
import { ErrorIcon } from "@shared/icons";
import {
  isDynamicImportError,
  reloadOnceForChunkError,
} from "@shared/utils/chunkReload";
import { reloadPage } from "@shared/utils/reloadPage";
import i18n from "@shared/i18n";

const { Paragraph, Title } = Typography;

interface Props {
  children: ReactNode;
  /** Optional label rendered in the fallback UI (e.g. "Super admin"). */
  context?: string;
  /**
   * Values watched while the fallback is showing: when any of them changes,
   * the error state is cleared so the children re-render. Pass the current
   * route (e.g. ``[location.pathname]``) so navigating away from a crashed
   * page recovers in place, without a full reload.
   */
  resetKeys?: unknown[];
}

interface State {
  error: Error | null;
}

function resetKeysChanged(
  prev: unknown[] | undefined,
  next: unknown[] | undefined,
): boolean {
  if (prev === next) return false;
  if (!prev || !next || prev.length !== next.length) return true;
  return prev.some((value, index) => !Object.is(value, next[index]));
}

/**
 * Top-level safety net. React unmounts the entire tree if a render throws
 * and there is no boundary; this surfaces as a blank white page with no
 * console error visible to the user.
 *
 * We catch here, log, and offer the user a way out (reload, go to login).
 */
export default class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    // A failed lazy/dynamic import (a stale chunk after a prod deploy, or a Vite
    // dev-server re-optimization in the dev Docker stack) is not an app bug —
    // reload once to pick up the current module URLs instead of dead-ending on
    // the error card. If the loop-guard blocks the reload (the chunk is
    // genuinely broken), fall through and show the recovery UI.
    if (isDynamicImportError(error) && reloadOnceForChunkError(error)) {
      return;
    }
    console.error("[ErrorBoundary] Uncaught render error:", error, info);
    // The production build strips the console line; this reaches GlitchTip
    // (a no-op without a DSN), with the component stack attached.
    captureReactException(error, info);
  }

  componentDidUpdate(prevProps: Props): void {
    // Recover from the fallback when the caller's reset keys change — e.g. the
    // route changed, so the crashed page is no longer mounted. Guarded on an
    // active error so ordinary prop churn never clears a healthy tree.
    if (
      this.state.error &&
      resetKeysChanged(prevProps.resetKeys, this.props.resetKeys)
    ) {
      this.setState({ error: null });
    }
  }

  private handleSignIn = () => {
    window.location.href = "/login";
  };

  // Plain markup rather than antd's Card and Result: this screen loads on
  // every visit, and those two bring tabs, skeletons and illustrations along.
  render() {
    if (!this.state.error) return this.props.children;

    return (
      <div className="error-boundary-page">
        <div className="error-boundary-card">
          <ErrorIcon className="error-boundary-icon" />
          <Title level={3} className="error-boundary-title">
            {i18n.t("errors.boundary.title")}
          </Title>
          <Paragraph type="secondary">
            {this.props.context
              ? i18n.t("errors.boundary.subtitle_context", {
                  context: this.props.context,
                })
              : i18n.t("errors.boundary.subtitle")}
          </Paragraph>
          <div className="error-boundary-actions">
            <Button type="primary" onClick={reloadPage}>
              {i18n.t("errors.boundary.reload")}
            </Button>
            {/* In a host application's frame the host signs people in, and
                the frame has no /login page. */}
            {window.top === window && (
              <Button onClick={this.handleSignIn}>
                {i18n.t("errors.boundary.sign_in")}
              </Button>
            )}
          </div>
          {import.meta.env.DEV && (
            // Raw error messages can leak internals (API URLs, ids,
            // library details) — dev-only. Production users get the
            // generic subtitle; the full error is in the console and
            // the error tracker either way.
            <Paragraph
              type="secondary"
              className="error-boundary-details mt-16 text-12"
            >
              <strong>{i18n.t("errors.boundary.details")}</strong>{" "}
              {this.state.error.message}
            </Paragraph>
          )}
        </div>
      </div>
    );
  }
}

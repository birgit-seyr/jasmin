/**
 * Reload the page, inside a host application's frame the whole host page.
 *
 * The router changes the frame's path, but the host serves only the frame's
 * start URL, so reloading the frame itself on any other page ends in a 404.
 * Host and frame share an origin; a parent that doesn't refuses the access,
 * and then only the own window reloads.
 */
export function reloadPage(): void {
  try {
    (window.top ?? window).location.reload();
  } catch {
    window.location.reload();
  }
}

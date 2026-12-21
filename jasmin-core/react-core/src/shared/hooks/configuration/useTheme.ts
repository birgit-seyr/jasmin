import { useMemo } from 'react';
import { useLocale } from '@shared/contexts/LocaleContext';
import { getCSSVariable, getCSSVariableAsNumber } from '@shared/utils/cssVariables';

/** The AntD theme's tokens, read from the design tokens in variables.css. */
export const useTheme = () => {
  const { theme } = useLocale();

  // `theme` is intentionally in the dep array even though the body doesn't
  // read it directly: the CSS variables we resolve here change whenever the
  // theme changes, so this memo must rebuild on a theme switch.
  return useMemo(
    () => {
      const primaryText = getCSSVariable('--color-primary');
      return {
        token: {
          colorPrimary: getCSSVariable('--color-primary-solid'),
          colorLink: primaryText,
          colorLinkHover: getCSSVariable('--color-primary-hover'),
          colorLinkActive: getCSSVariable('--color-primary-active'),
          colorSuccess: getCSSVariable('--color-success'),
          colorWarning: getCSSVariable('--color-warning'),
          colorError: getCSSVariable('--color-error'),
          colorInfo: getCSSVariable('--color-info'),
          colorTextDescription: getCSSVariable('--color-text-description'),
          // AntD's own placeholder grey reads at 1.8:1, and a select writes its
          // placeholder as text, which has to clear 4.5:1 like any other.
          colorTextPlaceholder: getCSSVariable('--color-text-description'),
          borderRadius: getCSSVariableAsNumber('--border-radius'),
        },
        // AntD writes these as text in a colour too light (or, in the dark
        // theme, too dark) to read on their background, so each takes the
        // readable text token instead. colorPrimary has to stay the dark
        // green that carries white text, which is unreadable as text on the
        // dark theme's surfaces; status tags and danger menu items are
        // written in the status colour itself, on its pale tint or on white.
        components: {
          Menu: { itemSelectedColor: primaryText, subMenuItemSelectedColor: primaryText },
          Tabs: { itemSelectedColor: primaryText, inkBarColor: primaryText },
          Tag: {
            colorSuccess: getCSSVariable('--color-success-text'),
            colorWarning: getCSSVariable('--color-warning-text'),
            colorError: getCSSVariable('--color-error-text'),
          },
          Dropdown: { colorError: getCSSVariable('--color-error-text') },
        },
      };
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the CSS variables change with the theme
    [theme],
  );
};

import { defineConfig } from 'astro/config';
import starlight from '@astrojs/starlight';
import nick from '../editors/vscode/syntaxes/nick.tmLanguage.json' with { type: 'json' };
import { lake } from './lake.mjs';

const page = (label, slug) => ({ label, slug });

export default defineConfig({
  site: 'https://samarthpande1510.github.io',
  base: '/NICK',
  trailingSlash: 'always',
  vite: {
    server: { fs: { allow: ['..'] } },
    optimizeDeps: { exclude: ['pyodide'] },
    worker: { format: 'es' },
  },
  integrations: [
    starlight({
      title: 'NICK',
      description: 'The trading language that won’t let you cheat.',
      logo: { src: './src/assets/logo.webp', alt: '' },
      favicon: '/favicon.png',
      routeMiddleware: './src/title.ts',
      head: [
        {
          tag: 'meta',
          attrs: {
            property: 'og:image',
            content:
              'https://raw.githubusercontent.com/Samarthpande1510/NICK/main/docs/assets/social.png',
          },
        },
      ],
      social: [
        { icon: 'github', label: 'GitHub', href: 'https://github.com/Samarthpande1510/NICK' },
      ],
      customCss: [
        '@fontsource/alegreya-sans/400.css',
        '@fontsource/alegreya-sans/400-italic.css',
        '@fontsource/alegreya-sans/700.css',
        '@fontsource-variable/jetbrains-mono/index.css',
        './src/styles/lake.css',
      ],
      components: {
        Head: './src/components/Head.astro',
        ThemeProvider: './src/components/AlwaysNight.astro',
        ThemeSelect: './src/components/Nothing.astro',
      },
      expressiveCode: {
        themes: [lake],
        useStarlightUiThemeColors: false,
        useStarlightDarkModeSwitch: false,
        shiki: { langs: [{ ...nick, name: 'nick' }] },
        defaultProps: { overridesByLang: { 'nick,bash,powershell': { wrap: true } } },
        styleOverrides: {
          borderRadius: '6px',
          borderColor: 'rgba(143, 211, 218, 0.22)',
          codeFontFamily: "'JetBrains Mono Variable', ui-monospace, Menlo, monospace",
          codeFontSize: '0.86rem',
          frames: {
            shadowColor: 'transparent',
            editorTabBarBackground: '#0a1c2d',
            editorActiveTabBackground: '#050f1a',
            editorActiveTabForeground: '#f0eac9',
            editorActiveTabIndicatorTopColor: 'transparent',
            editorTabBarBorderBottomColor: 'rgba(143, 211, 218, 0.22)',
            terminalTitlebarBackground: '#0a1c2d',
            terminalBackground: '#050f1a',
            terminalTitlebarBorderBottomColor: 'rgba(143, 211, 218, 0.22)',
          },
        },
      },
      sidebar: [
        page('Playground', 'playground'),
        {
          label: 'Learn NICK',
          items: [
            page('1. What is NICK?', 'start/what-is-nick'),
            page('2. Install it', 'start/install'),
            page('3. Your first strategy', 'start/first-strategy'),
            page('4. When is it known?', 'start/time'),
            page('5. Read an error', 'start/read-an-error'),
            page('6. Run a backtest', 'start/backtest'),
            page('7. Make it yours', 'start/make-it-yours'),
            page('Extra: six sneaky mistakes', 'start/six-mistakes'),
          ],
        },
        {
          label: 'The language',
          items: [
            page('What a file looks like', 'language/file'),
            page('Universe: which stocks', 'language/universe'),
            page('Prices and volume', 'language/prices'),
            page('Signals: name an idea', 'language/signals'),
            page('Maths and comparing', 'language/maths'),
            page('Rules: buy and sell', 'language/rules'),
            page('While you hold a stock', 'language/holding'),
            page('Splitting the money', 'language/allocate'),
            page('Costs and real life', 'language/costs'),
            page('Company data', 'language/data'),
            page('Allow: accept a problem', 'language/allow'),
          ],
        },
        {
          label: 'Functions',
          collapsed: true,
          items: [
            page('Find a function', 'functions/find'),
            page('Averages', 'functions/averages'),
            page('Highs, lows and swings', 'functions/swings'),
            page('How much it moved', 'functions/moves'),
            page('Crossings and streaks', 'functions/crossings'),
            page('Compare stocks', 'functions/compare'),
            page('How two things move together', 'functions/slopes'),
            page('Since the first day', 'functions/since-start'),
            page('Weeks and months', 'functions/weeks-months'),
            page('Small maths', 'functions/small-maths'),
            page('Missing values', 'functions/missing'),
            page('Functions that see the future', 'functions/future'),
          ],
        },
        {
          label: 'Errors',
          collapsed: true,
          items: [
            page('Find your error', 'errors/find'),
            page('E001: used too early', 'errors/e001'),
            page('E002: reads the future', 'errors/e002'),
            page('E003: whole-history number', 'errors/e003'),
            page('E004: centered window', 'errors/e004'),
            page('E005: wrong @ label', 'errors/e005'),
            page('E006: corrected later', 'errors/e006'),
            page('E007: wrong date', 'errors/e007'),
            page('E008: only the survivors', 'errors/e008'),
            page('E009: goes in a circle', 'errors/e009'),
            page('E010: gap filled backwards', 'errors/e010'),
            page('E011: unfinished week', 'errors/e011'),
            page('E100 to E301: typing mistakes', 'errors/typing'),
          ],
        },
        {
          label: 'Look it up',
          items: [
            page('Cheat sheet', 'reference/cheat-sheet'),
            page('Ready-made strategies', 'reference/recipes'),
            page('Commands', 'reference/commands'),
            page('Set up your editor', 'reference/editors'),
            page('Trading words', 'reference/words'),
            page('What NICK can’t do', 'reference/limits'),
            page('Where the idea comes from', 'reference/credits'),
          ],
        },
      ],
    }),
  ],
});

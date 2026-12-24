import type { CSSProperties, ReactElement } from 'react'

export type IconName =
  | 'workbench'
  | 'selection'
  | 'listing'
  | 'tasks'
  | 'more'
  | 'management'
  | 'approvals'
  | 'review'
  | 'market'
  | 'voice'
  | 'chat'
  | 'server'
  | 'model'
  | 'layers'
  | 'user'
  | 'plus'
  | 'send'
  | 'menu'
  | 'edit'
  | 'copy'
  | 'close'
  | 'assistant'
  | 'bell'
  | 'clip'
  | 'mic'
  | 'settings'
  | 'lock'
  | 'arrow'
  | 'chevron'

const PATHS: Record<IconName, ReactElement> = {
  workbench: <>
    <rect x="3" y="3" width="7" height="7" rx="1.6" />
    <rect x="14" y="3" width="7" height="7" rx="1.6" />
    <rect x="3" y="14" width="7" height="7" rx="1.6" />
    <rect x="14" y="14" width="7" height="7" rx="1.6" />
  </>,
  selection: <>
    <circle cx="10.5" cy="10.5" r="6" />
    <path d="m15.2 15.2 5.3 5.3" />
    <path d="m7.5 12 2.2-2.3 3.3 1.4" />
  </>,
  listing: <>
    <path d="m3.8 8.2 8.2-4.7 8.2 4.7L12 12.9 3.8 8.2Z" />
    <path d="M3.8 8.2v7.2l8.2 4.7 8.2-4.7V8.2" />
    <path d="M12 12.9v7.2" />
  </>,
  tasks: <>
    <rect x="4" y="3.5" width="16" height="17" rx="3" />
    <path d="m8 9 1.5 1.5L12 8" />
    <path d="m8 15 1.5 1.5L12 14" />
    <path d="M14 9.5h3M14 15.5h3" />
  </>,
  more: <>
    <circle cx="5" cy="12" r="1.3" fill="currentColor" stroke="none" />
    <circle cx="12" cy="12" r="1.3" fill="currentColor" stroke="none" />
    <circle cx="19" cy="12" r="1.3" fill="currentColor" stroke="none" />
  </>,
  management: <>
    <path d="M4 20V10M10 20V4M16 20v-7M22 20H2" />
    <path d="m4 7 5-3 5 5 6-5" />
  </>,
  approvals: <>
    <path d="M12 3 4.5 6v5.5c0 4.5 3 7.6 7.5 9.5 4.5-1.9 7.5-5 7.5-9.5V6L12 3Z" />
    <path d="m8.5 12.2 2.3 2.3 4.8-4.8" />
  </>,
  review: <>
    <path d="M3.5 12a8.5 8.5 0 1 0 2.4-6" />
    <path d="M3.5 4.5v4h4" />
    <path d="M12 7.5V12l3 2" />
  </>,
  market: <>
    <path d="M4 20V10M10 20V4M16 20v-7M22 20H2" />
    <path d="M4 10h2M10 4h2M16 13h2" />
  </>,
  voice: <>
    <path d="M4 5.5h16v10.2H9.2L4 20V5.5Z" />
    <path d="M8 9h8M8 12.3h5" />
  </>,
  chat: <>
    <path d="M4 5.5h16v11H9.5L4 20V5.5Z" />
    <path d="M8 9.2h8M8 12.5h5.5" />
  </>,
  server: <>
    <rect x="3.5" y="4" width="17" height="6" rx="2" />
    <rect x="3.5" y="14" width="17" height="6" rx="2" />
    <path d="M7 7h.01M7 17h.01M11 7h6M11 17h6" />
  </>,
  model: <>
    <path d="m12 3 1.3 4.2L17.5 8.5l-4.2 1.3L12 14l-1.3-4.2L6.5 8.5l4.2-1.3L12 3Z" />
    <path d="m19 14 .7 2.3L22 17l-2.3.7L19 20l-.7-2.3L16 17l2.3-.7L19 14Z" />
  </>,
  layers: <>
    <path d="m12 3 9 5-9 5-9-5 9-5Z" />
    <path d="m3 12 9 5 9-5M3 16l9 5 9-5" />
  </>,
  user: <>
    <circle cx="12" cy="8" r="4" />
    <path d="M4.5 21a7.5 7.5 0 0 1 15 0" />
  </>,
  plus: <path d="M12 5v14M5 12h14" />,
  send: <>
    <path d="m21 3-7.2 18-3.2-7.1L3 10.2 21 3Z" />
    <path d="m10.7 13.9 4.6-4.6" />
  </>,
  menu: <path d="M4 6h16M4 12h16M4 18h16" />,
  edit: <>
    <path d="m4 16.8-.7 3.9 3.9-.7L19 8.2l-3.2-3.2L4 16.8Z" />
    <path d="m14.2 6.4 3.2 3.2" />
  </>,
  copy: <>
    <rect x="8" y="8" width="12" height="12" rx="2.5" />
    <path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2" />
  </>,
  close: <path d="m6 6 12 12M18 6 6 18" />,
  assistant: <>
    <path d="m12 3 1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8L12 3Z" />
    <path d="m19 15 .7 2.3L22 18l-2.3.7L19 21l-.7-2.3L16 18l2.3-.7L19 15Z" />
  </>,
  bell: <>
    <path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9" />
    <path d="M10 21h4" />
  </>,
  clip: <path d="m8 12 6.2-6.2a3 3 0 0 1 4.2 4.2L10.6 18a5 5 0 0 1-7.1-7.1l7-7" />,
  mic: <>
    <rect x="9" y="3" width="6" height="11" rx="3" />
    <path d="M5 11a7 7 0 0 0 14 0M12 18v3M8 21h8" />
  </>,
  settings: <>
    <circle cx="12" cy="12" r="3" />
    <path d="M19.4 15a1.7 1.7 0 0 0 .3 1.9l.1.1-2.7 2.7-.1-.1a1.7 1.7 0 0 0-1.9-.3 1.7 1.7 0 0 0-1 1.6v.2h-3.8v-.2a1.7 1.7 0 0 0-1-1.6 1.7 1.7 0 0 0-1.9.3l-.1.1L4.7 17l.1-.1a1.7 1.7 0 0 0 .3-1.9 1.7 1.7 0 0 0-1.6-1H3.3v-3.8h.2a1.7 1.7 0 0 0 1.6-1 1.7 1.7 0 0 0-.3-1.9L4.7 7 7.4 4.3l.1.1a1.7 1.7 0 0 0 1.9.3 1.7 1.7 0 0 0 1-1.6v-.2h3.8v.2a1.7 1.7 0 0 0 1 1.6 1.7 1.7 0 0 0 1.9-.3l.1-.1L19.9 7l-.1.1a1.7 1.7 0 0 0-.3 1.9 1.7 1.7 0 0 0 1.6 1h.2v3.8h-.2a1.7 1.7 0 0 0-1.7 1.2Z" />
  </>,
  lock: <>
    <rect x="5" y="10" width="14" height="11" rx="3" />
    <path d="M8 10V7a4 4 0 0 1 8 0v3M12 15v2" />
  </>,
  arrow: <path d="M5 12h14M13 6l6 6-6 6" />,
  chevron: <path d="m9 5 7 7-7 7" />,
}

export default function AppIcon({ name, size = 18, className, style }: { name: IconName; size?: number; className?: string; style?: CSSProperties }) {
  return <svg
    className={className}
    style={style}
    width={size}
    height={size}
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="1.8"
    strokeLinecap="round"
    strokeLinejoin="round"
    aria-hidden="true"
    focusable="false"
  >{PATHS[name]}</svg>
}

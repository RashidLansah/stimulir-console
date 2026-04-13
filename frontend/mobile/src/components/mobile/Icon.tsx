import React from 'react';
import type { StyleProp, ViewStyle } from 'react-native';
import Svg, { Circle, Line, Path, Polyline, Rect } from 'react-native-svg';

export type IconName =
  | 'arrow-left'
  | 'bot'
  | 'building-2'
  | 'board'
  | 'camera'
  | 'calendar'
  | 'check'
  | 'chevron-down'
  | 'chevron-right'
  | 'clipboard'
  | 'clock'
  | 'eye'
  | 'file-text'
  | 'filter'
  | 'grid'
  | 'image'
  | 'inbox'
  | 'layers'
  | 'link'
  | 'link-off'
  | 'list'
  | 'log-out'
  | 'message-square'
  | 'message-square-text'
  | 'menu'
  | 'more-horizontal'
  | 'play'
  | 'plus'
  | 'radio'
  | 'refresh-cw'
  | 'search'
  | 'send'
  | 'settings'
  | 'skip-forward'
  | 'tag'
  | 'terminal'
  | 'trending-down'
  | 'trending-up'
  | 'minus'
  | 'globe'
  | 'x'
  | 'zap';

export function Icon({
  name,
  size = 16,
  color = '#020817',
  strokeWidth = 2,
  style,
}: {
  name: IconName;
  size?: number;
  color?: string;
  strokeWidth?: number;
  style?: StyleProp<ViewStyle>;
}) {
  const common = {
    stroke: color,
    strokeWidth,
    strokeLinecap: 'round' as const,
    strokeLinejoin: 'round' as const,
    fill: 'none',
  };

  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" style={style}>
      {name === 'x' ? (
        <>
          <Line x1="18" y1="6" x2="6" y2="18" {...common} />
          <Line x1="6" y1="6" x2="18" y2="18" {...common} />
        </>
      ) : null}

      {name === 'check' ? <Polyline points="20 6 9 17 4 12" {...common} /> : null}

      {name === 'skip-forward' ? (
        <>
          <Polyline points="5 4 15 12 5 20 5 4" {...common} />
          <Line x1="19" y1="5" x2="19" y2="19" {...common} />
        </>
      ) : null}

      {name === 'message-square' ? (
        <>
          <Rect x="3" y="4" width="18" height="14" rx="3" {...common} />
          <Path d="M8 18 L8 21 L12 18" {...common} />
        </>
      ) : null}

      {name === 'message-square-text' ? (
        <>
          <Path d="M22 17a2 2 0 0 1-2 2H6.828a2 2 0 0 0-1.414.586l-2.202 2.202A.71.71 0 0 1 2 21.286V5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2z" {...common} />
          <Path d="M7 11h10" {...common} />
          <Path d="M7 15h6" {...common} />
          <Path d="M7 7h8" {...common} />
        </>
      ) : null}

      {name === 'clipboard' ? (
        <>
          <Rect x="8" y="2" width="8" height="4" rx="1" ry="1" {...common} />
          <Path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2" {...common} />
          <Path d="M12 11h4" {...common} />
          <Path d="M12 16h4" {...common} />
          <Path d="M8 11h.01" {...common} />
          <Path d="M8 16h.01" {...common} />
        </>
      ) : null}

      {name === 'radio' ? (
        <>
          <Path d="M16.247 7.761a6 6 0 0 1 0 8.478" {...common} />
          <Path d="M19.075 4.933a10 10 0 0 1 0 14.134" {...common} />
          <Path d="M4.925 19.067a10 10 0 0 1 0-14.134" {...common} />
          <Path d="M7.753 16.239a6 6 0 0 1 0-8.478" {...common} />
          <Circle cx="12" cy="12" r="2" {...common} />
        </>
      ) : null}

      {name === 'bot' ? (
        <>
          <Rect x="7" y="8" width="10" height="10" rx="2" {...common} />
          <Path d="M12 4v4" {...common} />
          <Path d="M9 8V6h6v2" {...common} />
          <Circle cx="10" cy="12" r="1" fill={color} stroke="none" />
          <Circle cx="14" cy="12" r="1" fill={color} stroke="none" />
          <Path d="M10 15h4" {...common} />
          <Path d="M7 12H5" {...common} />
          <Path d="M19 12h-2" {...common} />
          <Path d="M10 18v2" {...common} />
          <Path d="M14 18v2" {...common} />
        </>
      ) : null}

      {name === 'more-horizontal' ? (
        <>
          <Circle cx="5" cy="12" r="1" fill={color} />
          <Circle cx="12" cy="12" r="1" fill={color} />
          <Circle cx="19" cy="12" r="1" fill={color} />
        </>
      ) : null}

      {name === 'menu' ? (
        <>
          <Line x1="4" y1="7" x2="20" y2="7" {...common} />
          <Line x1="4" y1="12" x2="20" y2="12" {...common} />
          <Line x1="4" y1="17" x2="20" y2="17" {...common} />
        </>
      ) : null}

      {name === 'layers' ? (
        <>
          <Polyline points="12 3 2 8 12 13 22 8 12 3" {...common} />
          <Polyline points="2 12 12 17 22 12" {...common} />
          <Polyline points="2 16 12 21 22 16" {...common} />
        </>
      ) : null}

      {name === 'list' ? (
        <>
          <Circle cx="5" cy="6" r="1" fill={color} />
          <Circle cx="5" cy="12" r="1" fill={color} />
          <Circle cx="5" cy="18" r="1" fill={color} />
          <Line x1="9" y1="6" x2="20" y2="6" {...common} />
          <Line x1="9" y1="12" x2="20" y2="12" {...common} />
          <Line x1="9" y1="18" x2="20" y2="18" {...common} />
        </>
      ) : null}

      {name === 'board' ? (
        <>
          <Rect x="3" y="4" width="18" height="16" rx="2" {...common} />
          <Line x1="10" y1="4" x2="10" y2="20" {...common} />
          <Line x1="16" y1="4" x2="16" y2="20" {...common} />
        </>
      ) : null}

      {name === 'building-2' ? (
        <>
          <Path d="M6 22V4c0-.5.2-1 .6-1.4C7 2.2 7.5 2 8 2h8c.5 0 1 .2 1.4.6.4.4.6.9.6 1.4v18Z" {...common} />
          <Path d="M6 12H4c-.5 0-1 .2-1.4.6C2.2 13 2 13.5 2 14v8h20v-8c0-.5-.2-1-.6-1.4-.4-.4-.9-.6-1.4-.6h-2" {...common} />
          <Line x1="10" y1="6" x2="14" y2="6" {...common} />
          <Line x1="10" y1="10" x2="14" y2="10" {...common} />
          <Line x1="10" y1="14" x2="14" y2="14" {...common} />
          <Line x1="10" y1="18" x2="14" y2="18" {...common} />
        </>
      ) : null}

      {name === 'filter' ? <Path d="M3 5h18l-7 8v6l-4-2v-4L3 5z" {...common} /> : null}

      {name === 'refresh-cw' ? (
        <>
          <Path d="M21 12a9 9 0 1 1-2.64-6.36" {...common} />
          <Polyline points="21 3 21 9 15 9" {...common} />
        </>
      ) : null}

      {name === 'chevron-down' ? <Polyline points="6 9 12 15 18 9" {...common} /> : null}

      {name === 'chevron-right' ? <Polyline points="9 6 15 12 9 18" {...common} /> : null}

      {name === 'arrow-left' ? (
        <>
          <Line x1="19" y1="12" x2="5" y2="12" {...common} />
          <Polyline points="12 5 5 12 12 19" {...common} />
        </>
      ) : null}

      {name === 'clock' ? (
        <>
          <Circle cx="12" cy="12" r="9" {...common} />
          <Line x1="12" y1="7" x2="12" y2="12" {...common} />
          <Line x1="12" y1="12" x2="16" y2="14" {...common} />
        </>
      ) : null}

      {name === 'calendar' ? (
        <>
          <Rect x="3" y="4" width="18" height="17" rx="2" {...common} />
          <Line x1="8" y1="2.5" x2="8" y2="6" {...common} />
          <Line x1="16" y1="2.5" x2="16" y2="6" {...common} />
          <Line x1="3" y1="9" x2="21" y2="9" {...common} />
        </>
      ) : null}

      {name === 'tag' ? <Path d="M20 10l-8 8-8-8V4h6l10 6z" {...common} /> : null}

      {name === 'trending-up' ? <Polyline points="3 17 10 10 14 14 21 7" {...common} /> : null}

      {name === 'trending-down' ? <Polyline points="3 7 10 14 14 10 21 17" {...common} /> : null}

      {name === 'minus' ? <Line x1="5" y1="12" x2="19" y2="12" {...common} /> : null}

      {name === 'globe' ? (
        <>
          <Circle cx="12" cy="12" r="9" {...common} />
          <Path d="M2 12h20" {...common} />
          <Path d="M12 3a15 15 0 0 1 0 18" {...common} />
          <Path d="M12 3a15 15 0 0 0 0 18" {...common} />
        </>
      ) : null}

      {name === 'plus' ? (
        <>
          <Line x1="12" y1="5" x2="12" y2="19" {...common} />
          <Line x1="5" y1="12" x2="19" y2="12" {...common} />
        </>
      ) : null}

      {name === 'send' ? <Path d="M3 20l18-8L3 4l2 7 10 1-10 1-2 7z" {...common} /> : null}

      {name === 'terminal' ? (
        <>
          <Polyline points="4 7 9 12 4 17" {...common} />
          <Line x1="11" y1="17" x2="19" y2="17" {...common} />
        </>
      ) : null}

      {name === 'link' ? (
        <>
          <Path d="M10 13a5 5 0 0 1 0-7l1-1a5 5 0 0 1 7 7l-1 1" {...common} />
          <Path d="M14 11a5 5 0 0 1 0 7l-1 1a5 5 0 0 1-7-7l1-1" {...common} />
        </>
      ) : null}

      {name === 'link-off' ? (
        <>
          <Path d="M10 13a5 5 0 0 1 0-7l1-1a5 5 0 0 1 7 7l-1 1" {...common} />
          <Path d="M14 11a5 5 0 0 1 0 7l-1 1a5 5 0 0 1-7-7l1-1" {...common} />
          <Line x1="3" y1="3" x2="21" y2="21" {...common} />
        </>
      ) : null}

      {name === 'zap' ? <Path d="M13 2L4 14h7l-1 8 9-12h-7l1-8z" {...common} /> : null}

      {name === 'search' ? (
        <>
          <Circle cx="11" cy="11" r="7" {...common} />
          <Line x1="16.5" y1="16.5" x2="21" y2="21" {...common} />
        </>
      ) : null}

      {name === 'eye' ? (
        <>
          <Path d="M1 12s4-7 11-7 11 7 11 7-4 7-11 7-11-7-11-7z" {...common} />
          <Circle cx="12" cy="12" r="3" {...common} />
        </>
      ) : null}

      {name === 'play' ? <Polyline points="5 3 19 12 5 21 5 3" {...common} /> : null}

      {name === 'grid' ? (
        <>
          <Rect x="3" y="3" width="7" height="7" {...common} />
          <Rect x="14" y="3" width="7" height="7" {...common} />
          <Rect x="3" y="14" width="7" height="7" {...common} />
          <Rect x="14" y="14" width="7" height="7" {...common} />
        </>
      ) : null}

      {name === 'inbox' ? (
        <>
          <Polyline points="22 13 16 13 14 16 10 16 8 13 2 13" {...common} />
          <Path d="M5.5 4H18.5L22 13v6a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2v-6l3.5-9z" {...common} />
        </>
      ) : null}

      {name === 'log-out' ? (
        <>
          <Path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" {...common} />
          <Polyline points="16 17 21 12 16 7" {...common} />
          <Line x1="21" y1="12" x2="9" y2="12" {...common} />
        </>
      ) : null}

      {name === 'settings' ? (
        <>
          <Circle cx="12" cy="12" r="3" {...common} />
          <Path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.68 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.68a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" {...common} />
        </>
      ) : null}

      {name === 'camera' ? (
        <>
          <Rect x="3" y="7" width="18" height="13" rx="2" {...common} />
          <Circle cx="12" cy="13.5" r="3.5" {...common} />
          <Path d="M8 7l1.5-2h5L16 7" {...common} />
        </>
      ) : null}

      {name === 'image' ? (
        <>
          <Rect x="3" y="4" width="18" height="16" rx="2" {...common} />
          <Circle cx="9" cy="10" r="1.6" {...common} />
          <Path d="M5 17l4-4 3 3 4-5 3 6" {...common} />
        </>
      ) : null}

      {name === 'file-text' ? (
        <>
          <Path d="M7 3h8l4 4v14H7z" {...common} />
          <Polyline points="15 3 15 7 19 7" {...common} />
          <Line x1="10" y1="12" x2="16" y2="12" {...common} />
          <Line x1="10" y1="16" x2="16" y2="16" {...common} />
        </>
      ) : null}
    </Svg>
  );
}

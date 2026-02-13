import React from 'react';
import { Zap, Chrome, Bot } from 'lucide-react';
import { cn } from '@/lib/utils';

interface ExecutorBadgeProps {
  type: 'lightpanda' | 'chrome_headless' | 'browser_use' | string;
  className?: string;
  showLabel?: boolean;
}

const executorConfig = {
  lightpanda: {
    icon: <Zap className="w-3 h-3" />,
    label: 'Lightpanda',
    color: 'bg-amber-100 text-amber-700 border-amber-200',
    description: '9x faster execution'
  },
  chrome_headless: {
    icon: <Chrome className="w-3 h-3" />,
    label: 'Chrome',
    color: 'bg-blue-100 text-blue-700 border-blue-200',
    description: 'Full Chrome browser'
  },
  browser_use: {
    icon: <Bot className="w-3 h-3" />,
    label: 'Browser Use',
    color: 'bg-slate-100 text-slate-700 border-slate-200',
    description: 'Legacy AI agent'
  }
};

export function ExecutorBadge({ type, className, showLabel = true }: ExecutorBadgeProps) {
  const config = executorConfig[type as keyof typeof executorConfig] || executorConfig.lightpanda;
  
  return (
    <span 
      className={cn(
        "inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium border",
        config.color,
        className
      )}
      title={config.description}
    >
      {config.icon}
      {showLabel && <span>{config.label}</span>}
    </span>
  );
}

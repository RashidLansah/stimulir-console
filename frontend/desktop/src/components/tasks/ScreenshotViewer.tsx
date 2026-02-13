import React, { useState } from 'react';
import { 
  ChevronLeft, 
  ChevronRight, 
  Maximize2, 
  ZoomIn,
  X
} from 'lucide-react';
import { cn } from '@/lib/utils';

interface BrowserHistoryStep {
  type: string;
  description: string;
  screenshot_url?: string;
  step_number: number;
  url?: string;
  is_done?: boolean;
  error?: string;
  extracted_content?: string;
}

interface BrowserAttempt {
  attempt_number: number;
  history: BrowserHistoryStep[];
  research_confidence?: number;
}

interface ScreenshotViewerProps {
  attempts: BrowserAttempt[];
  selectedAttempt: number;
  selectedStep: number;
  onSelectStep: (stepIdx: number) => void;
  isExecuting: boolean;
}

export function ScreenshotViewer({
  attempts,
  selectedAttempt,
  selectedStep,
  onSelectStep,
  isExecuting,
}: ScreenshotViewerProps) {
  const attempt = attempts.find(a => a.attempt_number === selectedAttempt);
  const steps = attempt?.history || [];
  const currentStep = steps[selectedStep];
  const hasScreenshots = steps.some(s => s.screenshot_url);
  const [isZoomed, setIsZoomed] = useState(false);

  const stepsWithScreenshots = steps.filter(s => s.screenshot_url);
  const screenshotIndex = stepsWithScreenshots.findIndex(
    s => s.step_number === currentStep?.step_number
  );

  const handlePrev = () => {
    if (screenshotIndex > 0) {
      const prevStep = stepsWithScreenshots[screenshotIndex - 1];
      const prevIndex = steps.findIndex(s => s.step_number === prevStep.step_number);
      onSelectStep(prevIndex >= 0 ? prevIndex : selectedStep - 1);
    } else if (selectedStep > 0) {
      onSelectStep(selectedStep - 1);
    }
  };

  const handleNext = () => {
    if (screenshotIndex < stepsWithScreenshots.length - 1) {
      const nextStep = stepsWithScreenshots[screenshotIndex + 1];
      const nextIndex = steps.findIndex(s => s.step_number === nextStep.step_number);
      onSelectStep(nextIndex >= 0 ? nextIndex : selectedStep + 1);
    } else if (selectedStep < steps.length - 1) {
      onSelectStep(selectedStep + 1);
    }
  };

  const currentScreenshot = currentStep?.screenshot_url;

  return (
    <div className="h-full flex flex-col bg-secondary/10">
      {/* Main Screenshot Area */}
      <div className="flex-1 relative overflow-hidden">
        {currentScreenshot ? (
          <div className="relative h-full">
            {/* Screenshot */}
            <img
              src={currentScreenshot}
              alt={currentStep?.description || `Step ${selectedStep + 1}`}
              className={cn(
                "w-full h-full object-contain transition-transform duration-200",
                isZoomed && "cursor-zoom-out",
                !isZoomed && "cursor-zoom-in"
              )}
              onClick={() => setIsZoomed(!isZoomed)}
            />

            {/* Navigation Overlay */}
            <div className="absolute inset-0 flex items-center justify-between px-2 opacity-0 hover:opacity-100 transition-opacity">
              <button
                onClick={handlePrev}
                disabled={selectedStep === 0}
                className="p-2 rounded-full bg-black/60 text-white hover:bg-black/80 disabled:opacity-30"
              >
                <ChevronLeft className="w-5 h-5" />
              </button>
              <button
                onClick={handleNext}
                disabled={selectedStep === steps.length - 1}
                className="p-2 rounded-full bg-black/60 text-white hover:bg-black/80 disabled:opacity-30"
              >
                <ChevronRight className="w-5 h-5" />
              </button>
            </div>

            {/* Zoom Button */}
            <button
              onClick={() => setIsZoomed(!isZoomed)}
              className="absolute top-2 right-2 p-1.5 rounded-full bg-black/60 text-white hover:bg-black/80"
            >
              {isZoomed ? (
                <X className="w-4 h-4" />
              ) : (
                <Maximize2 className="w-4 h-4" />
              )}
            </button>

            {/* Step Badge */}
            <div className="absolute top-2 left-2 px-2 py-1 rounded-full bg-black/60 text-white text-xs font-medium">
              Step {selectedStep + 1}/{steps.length}
            </div>
          </div>
        ) : (
          <div className="flex items-center justify-center h-full">
            <div className="text-center">
              <div className="w-16 h-16 rounded-full bg-secondary mx-auto mb-3 flex items-center justify-center">
                <ZoomIn className="w-6 h-6 text-muted-foreground" />
              </div>
              <p className="text-sm text-muted-foreground">No screenshot for this step</p>
              {isExecuting && (
                <p className="text-xs text-muted-foreground mt-1">Research in progress...</p>
              )}
            </div>
          </div>
        )}
      </div>

      {/* Thumbnail Strip */}
      {stepsWithScreenshots.length > 1 && (
        <div className="px-2 py-2 bg-card border-t border-border">
          <div className="flex gap-1.5 overflow-x-auto pb-1">
            {stepsWithScreenshots.map((step) => {
              const stepIndex = steps.findIndex(s => s.step_number === step.step_number);
              const isActive = step.step_number === currentStep?.step_number;

              return (
                <button
                  key={step.step_number}
                  onClick={() => onSelectStep(stepIndex)}
                  className={cn(
                    "flex-shrink-0 w-14 h-10 rounded overflow-hidden border-2 transition-all",
                    isActive 
                      ? "border-primary ring-1 ring-primary" 
                      : "border-border hover:border-muted-foreground/50"
                  )}
                >
                  <img
                    src={step.screenshot_url}
                    alt={step.description || `Step ${step.step_number}`}
                    className="w-full h-full object-cover"
                  />
                </button>
              );
            })}
          </div>
        </div>
      )}

      {/* Step Info Bar */}
      <div className="px-3 py-2 bg-card border-t border-border">
        <div className="flex items-start justify-between gap-2">
          <div className="flex-1 min-w-0">
            <p className="text-sm font-medium text-foreground line-clamp-2">
              {currentStep?.description || `Step ${selectedStep + 1}`}
            </p>
            {currentStep?.url && (
              <p className="text-xs text-muted-foreground truncate mt-0.5">
                {currentStep.url}
              </p>
            )}
          </div>
          <div className="flex-shrink-0 flex items-center gap-2 text-xs text-muted-foreground">
            <span className="px-1.5 py-0.5 rounded bg-secondary">
              {selectedStep + 1}/{steps.length}
            </span>
          </div>
        </div>

        {/* Extracted Content Preview */}
        {currentStep?.extracted_content && (
          <div className="mt-2 p-2 rounded bg-secondary/50 text-xs text-muted-foreground max-h-20 overflow-y-auto">
            <span className="font-medium">Extracted:</span> {currentStep.extracted_content}
          </div>
        )}

        {/* Error Message */}
        {currentStep?.error && (
          <div className="mt-2 p-2 rounded bg-red-50 dark:bg-red-950/30 border border-red-200 dark:border-red-800 text-xs text-red-700 dark:text-red-400">
            <span className="font-medium">Error:</span> {currentStep.error}
          </div>
        )}
      </div>
    </div>
  );
}
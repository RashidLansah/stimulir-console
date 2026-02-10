import React from 'react';
import { 
  CheckCircle2, 
  XCircle, 
  Clock, 
  ArrowRight, 
  LogIn, 
  Building2, 
  Search, 
  FileCheck,
  AlertCircle,
  GitBranch,
  Circle
} from 'lucide-react';
import { cn } from '@/lib/utils';

interface FlowStep {
  id: string;
  label: string;
  icon: React.ReactNode;
  status: 'completed' | 'failed' | 'pending' | 'current';
  duration?: string;
  details?: string;
  branches?: FlowBranch[];
}

interface FlowBranch {
  condition: string;
  steps: FlowStep[];
  status: 'taken' | 'not_taken' | 'pending';
}

interface BookkeeperFlowDiagramProps {
  phase: 'login' | 'reconciliation' | 'complete';
  currentStep?: number;
  stepResults?: Record<number, { success: boolean; duration_ms: number; error?: string }>;
  className?: string;
}

export function BookkeeperFlowDiagram({ 
  phase, 
  currentStep = 0, 
  stepResults = {},
  className 
}: BookkeeperFlowDiagramProps) {
  
  const getStepStatus = (stepNumber: number): FlowStep['status'] => {
    if (stepResults[stepNumber]) {
      return stepResults[stepNumber].success ? 'completed' : 'failed';
    }
    if (stepNumber === currentStep) return 'current';
    if (stepNumber < currentStep) return 'pending';
    return 'pending';
  };

  const loginFlow: FlowStep[] = [
    {
      id: 'login-1',
      label: 'Navigate to Xero',
      icon: <LogIn className="w-5 h-5" />,
      status: getStepStatus(1),
      details: 'https://login.xero.com/'
    },
    {
      id: 'login-2',
      label: 'Wait for Page Load',
      icon: <Clock className="w-5 h-5" />,
      status: getStepStatus(2),
      details: 'Wait 3s for React SPA'
    },
    {
      id: 'login-3',
      label: 'Check Login State',
      icon: <Search className="w-5 h-5" />,
      status: getStepStatus(3),
      branches: [
        {
          condition: 'Already logged in',
          steps: [],
          status: 'not_taken'
        },
        {
          condition: 'Needs login',
          steps: [
            {
              id: 'login-4',
              label: 'Fill Email',
              icon: <FileCheck className="w-5 h-5" />,
              status: getStepStatus(4)
            },
            {
              id: 'login-5',
              label: 'Fill Password',
              icon: <FileCheck className="w-5 h-5" />,
              status: getStepStatus(5)
            },
            {
              id: 'login-6',
              label: 'Click Login',
              icon: <ArrowRight className="w-5 h-5" />,
              status: getStepStatus(6)
            }
          ],
          status: 'taken'
        }
      ]
    },
    {
      id: 'login-7',
      label: 'Verify Dashboard',
      icon: <CheckCircle2 className="w-5 h-5" />,
      status: getStepStatus(7),
      details: 'Confirm successful login'
    }
  ];

  const reconciliationFlow: FlowStep[] = [
    {
      id: 'recon-1',
      label: 'Navigate to Bank Accounts',
      icon: <Building2 className="w-5 h-5" />,
      status: getStepStatus(8),
      details: 'Go to Business → Bank accounts'
    },
    {
      id: 'recon-2',
      label: 'Select Mettle Account',
      icon: <Building2 className="w-5 h-5" />,
      status: getStepStatus(9),
      details: 'Click Mettle bank card'
    },
    {
      id: 'recon-3',
      label: 'Start Reconciliation',
      icon: <ArrowRight className="w-5 h-5" />,
      status: getStepStatus(10),
      details: 'Click "Reconcile X items"'
    },
    {
      id: 'recon-4',
      label: 'Find Transaction',
      icon: <Search className="w-5 h-5" />,
      status: getStepStatus(11),
      details: 'Scan for amount + vendor'
    },
    {
      id: 'recon-5',
      label: 'Check for Match',
      icon: <GitBranch className="w-5 h-5" />,
      status: getStepStatus(12),
      branches: [
        {
          condition: 'Match found',
          steps: [
            {
              id: 'recon-5a',
              label: 'Select Match',
              icon: <CheckCircle2 className="w-5 h-5" />,
              status: getStepStatus(12)
            }
          ],
          status: 'taken'
        },
        {
          condition: 'No match',
          steps: [
            {
              id: 'recon-6',
              label: 'Create Transaction',
              icon: <FileCheck className="w-5 h-5" />,
              status: getStepStatus(13)
            },
            {
              id: 'recon-7',
              label: 'Fill Vendor',
              icon: <FileCheck className="w-5 h-5" />,
              status: getStepStatus(14)
            },
            {
              id: 'recon-8',
              label: 'Fill Account Code',
              icon: <FileCheck className="w-5 h-5" />,
              status: getStepStatus(15)
            }
          ],
          status: 'not_taken'
        }
      ]
    },
    {
      id: 'recon-9',
      label: 'Confirm Reconciliation',
      icon: <CheckCircle2 className="w-5 h-5" />,
      status: getStepStatus(16),
      details: 'Click OK to reconcile'
    }
  ];

  const renderStep = (step: FlowStep, index: number, isLast: boolean) => {
    const isCompleted = step.status === 'completed';
    const isFailed = step.status === 'failed';
    const isCurrent = step.status === 'current';
    
    return (
      <div key={step.id} className="relative">
        {/* Step Card */}
        <div className={cn(
          "flex items-center gap-4 p-4 rounded-xl border-2 transition-all",
          isCompleted && "bg-green-50 border-green-500",
          isFailed && "bg-red-50 border-red-500",
          isCurrent && "bg-blue-50 border-blue-500 shadow-lg",
          !isCompleted && !isFailed && !isCurrent && "bg-muted border-border"
        )}>
          {/* Icon */}
          <div className={cn(
            "flex items-center justify-center w-12 h-12 rounded-full shrink-0",
            isCompleted && "bg-green-100 text-green-700",
            isFailed && "bg-red-100 text-red-700",
            isCurrent && "bg-blue-100 text-blue-700 animate-pulse",
            !isCompleted && !isFailed && !isCurrent && "bg-muted text-muted-foreground"
          )}>
            {step.icon}
          </div>
          
          {/* Content */}
          <div className="flex-1 min-w-0">
            <div className="flex items-center gap-2">
              <h4 className={cn(
                "font-semibold",
                isFailed && "text-red-700"
              )}>
                {step.label}
              </h4>
              {isCompleted && <CheckCircle2 className="w-4 h-4 text-green-500" />}
              {isFailed && <XCircle className="w-4 h-4 text-red-500" />}
              {isCurrent && <Circle className="w-4 h-4 text-blue-500 fill-blue-500" />}
            </div>
            {step.details && (
              <p className="text-sm text-muted-foreground mt-1">{step.details}</p>
            )}
            {stepResults[parseInt(step.id.split('-')[1])] && (
              <p className="text-xs text-muted-foreground mt-1">
                Duration: {(stepResults[parseInt(step.id.split('-')[1])].duration_ms / 1000).toFixed(2)}s
              </p>
            )}
          </div>
        </div>
        
        {/* Connection Line */}
        {!isLast && (
          <div className={cn(
            "absolute left-1/2 -translate-x-1/2 w-0.5 h-6",
            isCompleted ? "bg-green-500" : "bg-border"
          )} />
        )}
        
        {/* Branches */}
        {step.branches && step.branches.length > 0 && (
          <div className="mt-6 ml-8 space-y-4">
            {step.branches.map((branch, branchIdx) => (
              <div key={branchIdx} className="relative">
                {/* Branch Label */}
                <div className={cn(
                  "flex items-center gap-2 px-3 py-1.5 rounded-full text-sm font-medium mb-3 w-fit",
                  branch.status === 'taken' 
                    ? "bg-green-100 text-green-700 border border-green-300"
                    : branch.status === 'not_taken'
                    ? "bg-muted text-muted-foreground border border-border"
                    : "bg-blue-100 text-blue-700 border border-blue-300"
                )}>
                  <GitBranch className="w-4 h-4" />
                  {branch.condition}
                </div>
                
                {/* Branch Steps */}
                {branch.steps.length > 0 && (
                  <div className="ml-6 space-y-2">
                    {branch.steps.map((branchStep, stepIdx) => (
                      <div key={branchStep.id} className="relative">
                        {renderStep(branchStep, stepIdx, stepIdx === branch.steps.length - 1)}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </div>
    );
  };

  return (
    <div className={cn("space-y-8", className)}>
      {/* Phase 1: Login */}
      {(phase === 'login' || phase === 'reconciliation' || phase === 'complete') && (
        <div className="space-y-4">
          <div className="flex items-center gap-3 pb-2 border-b">
            <div className="flex items-center justify-center w-10 h-10 rounded-full bg-blue-100 text-blue-700">
              <span className="font-bold">1</span>
            </div>
            <div>
              <h3 className="font-semibold text-lg">Xero Login</h3>
              <p className="text-sm text-muted-foreground">Authenticate to Xero</p>
            </div>
          </div>
          
          <div className="space-y-6">
            {loginFlow.map((step, index) => (
              <div key={step.id}>
                {renderStep(step, index, index === loginFlow.length - 1 && phase === 'login')}
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Phase 2: Reconciliation */}
      {(phase === 'reconciliation' || phase === 'complete') && (
        <div className="space-y-4">
          <div className="flex items-center gap-3 pb-2 border-b">
            <div className="flex items-center justify-center w-10 h-10 rounded-full bg-purple-100 text-purple-700">
              <span className="font-bold">2</span>
            </div>
            <div>
              <h3 className="font-semibold text-lg">Bank Reconciliation</h3>
              <p className="text-sm text-muted-foreground">Match and reconcile transactions</p>
            </div>
          </div>
          
          <div className="space-y-6">
            {reconciliationFlow.map((step, index) => (
              <div key={step.id}>
                {renderStep(step, index, index === reconciliationFlow.length - 1)}
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Success State */}
      {phase === 'complete' && (
        <div className="flex items-center justify-center p-8 bg-green-50 rounded-xl border-2 border-green-500">
          <div className="text-center">
            <CheckCircle2 className="w-16 h-16 text-green-500 mx-auto mb-4" />
            <h3 className="text-xl font-bold text-green-800">Bookkeeping Complete!</h3>
            <p className="text-green-700 mt-2">Transaction successfully reconciled</p>
          </div>
        </div>
      )}

      {/* Error State */}
      {Object.values(stepResults).some(r => !r.success) && (
        <div className="p-4 bg-red-50 border border-red-200 rounded-lg">
          <div className="flex items-center gap-2 text-red-800 mb-2">
            <AlertCircle className="w-5 h-5" />
            <h4 className="font-semibold">Execution Failed</h4>
          </div>
          <div className="space-y-1">
            {Object.entries(stepResults)
              .filter(([_, result]) => !result.success)
              .map(([stepNum, result]) => (
                <p key={stepNum} className="text-sm text-red-700">
                  Step {stepNum}: {result.error || 'Unknown error'}
                </p>
              ))}
          </div>
        </div>
      )}
    </div>
  );
}

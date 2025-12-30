import React, { useEffect, useState } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import { SessionReplayViewer, BrowserSession } from '@/components/replay/SessionReplayViewer';
import apiClient from '@/lib/api/client';

// Demo/mock session for development
const DEMO_SESSION: BrowserSession = {
  id: 'demo-session',
  taskId: 'task-1',
  startTime: '2024-01-15T10:00:00Z',
  endTime: '2024-01-15T10:02:30Z',
  duration: 150,
  url: 'https://app.booking.com/invoice/12345',
  title: 'Demo: Booking.com Invoice Processing',
  actions: [
    { id: 'a1', type: 'navigate', timestamp: 0, description: 'Navigated to Booking.com', url: 'https://booking.com' },
    { id: 'a2', type: 'click', timestamp: 5, description: 'Clicked Login button', element: '#login-btn', coordinates: { x: 80, y: 10 } },
    { id: 'a3', type: 'type', timestamp: 12, description: 'Entered email address', element: '#email-input', value: 'user@company.com' },
    { id: 'a4', type: 'click', timestamp: 18, description: 'Clicked password field', element: '#password-input', coordinates: { x: 50, y: 40 } },
    { id: 'a5', type: 'type', timestamp: 22, description: 'Entered password', element: '#password-input' },
    { id: 'a6', type: 'click', timestamp: 28, description: 'Submitted login form', element: '#submit-btn', coordinates: { x: 50, y: 60 } },
    { id: 'a7', type: 'navigate', timestamp: 35, description: 'Navigated to invoices page', url: 'https://booking.com/invoices' },
    { id: 'a8', type: 'click', timestamp: 45, description: 'Clicked invoice #12345', element: '.invoice-row', coordinates: { x: 30, y: 45 } },
    { id: 'a9', type: 'click', timestamp: 55, description: 'Downloaded PDF invoice', element: '#download-pdf', coordinates: { x: 70, y: 20 } },
    { id: 'a10', type: 'screenshot', timestamp: 60, description: 'Captured invoice screenshot' },
    { id: 'a11', type: 'navigate', timestamp: 75, description: 'Navigated to accounting software', url: 'https://xero.com' },
    { id: 'a12', type: 'click', timestamp: 85, description: 'Opened Bills & Expenses', element: '#bills-nav', coordinates: { x: 15, y: 35 } },
    { id: 'a13', type: 'click', timestamp: 95, description: 'Clicked Create Bill', element: '#create-bill-btn', coordinates: { x: 85, y: 15 } },
    { id: 'a14', type: 'form_fill', timestamp: 105, description: 'Filled invoice details from extracted data' },
    { id: 'a15', type: 'click', timestamp: 125, description: 'Saved bill as draft', element: '#save-draft-btn', coordinates: { x: 50, y: 90 } },
    { id: 'a16', type: 'screenshot', timestamp: 130, description: 'Captured confirmation screenshot' },
  ],
  screenshots: [
    { timestamp: 0, url: 'https://images.unsplash.com/photo-1460925895917-afdab827c52f?w=1200&q=80' },
    { timestamp: 35, url: 'https://images.unsplash.com/photo-1551288049-bebda4e38f71?w=1200&q=80' },
    { timestamp: 55, url: 'https://images.unsplash.com/photo-1554224155-6726b3ff858f?w=1200&q=80' },
    { timestamp: 60, url: 'https://images.unsplash.com/photo-1586281380349-632531db7ed4?w=1200&q=80' },
    { timestamp: 95, url: 'https://images.unsplash.com/photo-1611974789855-9c2a0a7236a3?w=1200&q=80' },
    { timestamp: 130, url: 'https://images.unsplash.com/photo-1454165804606-c3d57bc86b40?w=1200&q=80' },
  ],
  networkRequests: [
    { id: 'n1', timestamp: 0, method: 'GET', url: 'https://booking.com/', status: 200, duration: 245, size: 52400 },
    { id: 'n2', timestamp: 28, method: 'POST', url: 'https://booking.com/api/auth/login', status: 200, duration: 890, size: 1024 },
    { id: 'n3', timestamp: 35, method: 'GET', url: 'https://booking.com/api/invoices', status: 200, duration: 340, size: 8500 },
    { id: 'n4', timestamp: 55, method: 'GET', url: 'https://booking.com/api/invoices/12345/pdf', status: 200, duration: 1200, size: 254000 },
    { id: 'n5', timestamp: 75, method: 'GET', url: 'https://xero.com/', status: 200, duration: 320, size: 48200 },
    { id: 'n6', timestamp: 85, method: 'GET', url: 'https://xero.com/api/bills', status: 200, duration: 280, size: 12400 },
    { id: 'n7', timestamp: 125, method: 'POST', url: 'https://xero.com/api/bills', status: 201, duration: 540, size: 2048 },
  ],
};

export function SessionReplay() {
  const { sessionId } = useParams<{ sessionId: string }>();
  const navigate = useNavigate();
  const [session, setSession] = useState<BrowserSession | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const fetchSession = async () => {
      try {
        // For demo purposes, use mock data
        // In production, this would fetch from the API:
        // const response = await apiClient.get(`/api/v1/sessions/${sessionId}`);
        // setSession(response.data);
        
        if (sessionId === 'demo') {
          setSession(DEMO_SESSION);
        } else {
          // Try to fetch from API
          try {
            const response = await apiClient.get(`/api/v1/sessions/${sessionId}`);
            setSession(response.data);
          } catch (apiError) {
            // Fallback to demo session with modified ID
            setSession({ ...DEMO_SESSION, id: sessionId || 'unknown' });
          }
        }
      } catch (err) {
        setError('Failed to load session');
        console.error('Failed to fetch session:', err);
      } finally {
        setLoading(false);
      }
    };

    fetchSession();
  }, [sessionId]);

  const handleClose = () => {
    navigate('/');
  };

  if (loading) {
    return (
      <div className="h-screen bg-black flex items-center justify-center">
        <div className="flex flex-col items-center gap-4">
          <div className="w-12 h-12 border-4 border-primary border-t-transparent rounded-full animate-spin" />
          <p className="text-gray-400">Loading session replay...</p>
        </div>
      </div>
    );
  }

  if (error || !session) {
    return (
      <div className="h-screen bg-black flex items-center justify-center">
        <div className="text-center">
          <p className="text-red-400 text-xl mb-4">{error || 'Session not found'}</p>
          <button
            onClick={handleClose}
            className="px-4 py-2 bg-primary text-white rounded-lg hover:bg-primary/90"
          >
            Back to Dashboard
          </button>
        </div>
      </div>
    );
  }

  return <SessionReplayViewer session={session} onClose={handleClose} />;
}


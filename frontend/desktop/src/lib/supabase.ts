import { createClient } from '@supabase/supabase-js'

const supabaseUrl = import.meta.env.VITE_SUPABASE_URL
const supabaseAnonKey = import.meta.env.VITE_SUPABASE_ANON_KEY
const isTest = import.meta.env.MODE === 'test'

const effectiveUrl = supabaseUrl || (isTest ? 'http://localhost:54321' : '')
const effectiveAnonKey = supabaseAnonKey || (isTest ? 'test-anon-key' : '')

if (!effectiveUrl || !effectiveAnonKey) {
  throw new Error('Missing Supabase environment variables')
}

export const supabase = createClient(effectiveUrl, effectiveAnonKey, {
  // Unit tests import modules that depend on `supabase` but don't actually
  // need a real project. Disabling auth persistence keeps jsdom isolated.
  auth: {
    persistSession: !isTest,
    autoRefreshToken: !isTest,
    detectSessionInUrl: !isTest,
  },
})

import { useCallback, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useSnackbar } from 'notistack';
import { getTemplateSuggestions, runInteractiveAudit, runInteractiveSingle } from '../services/interactiveApiService';
import { DOMAINS } from '../utils/constants';

export function useSkuMatch() {
  const { enqueueSnackbar } = useSnackbar();
  const [searchParams, setSearchParams] = useSearchParams();

  const [auditTrace, setAuditTrace] = useState(null);
  const [auditLoading, setAuditLoading] = useState(false);

  const viewMode = searchParams.get('view') === 'audit' && auditTrace ? 'audit' : 'interactive';
  const setViewMode = useCallback(
    (nextMode) => {
      setSearchParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          if (nextMode === 'audit') {
            next.set('view', 'audit');
          } else {
            next.delete('view');
          }
          return next;
        },
        { replace: false }
      );
    },
    [setSearchParams]
  );

  const [sku, setSku] = useState('Red Bull Energy Drink 250ml');
  const [price, setPrice] = useState('');
  const [description, setDescription] = useState('');
  const [category, setCategory] = useState('');
  const [task, setTask] = useState('pipeline');
  const [domain, setDomain] = useState(DOMAINS[0]);

  const [result, setResult] = useState(null);
  const [resultTask, setResultTask] = useState('pipeline');
  const [loading, setLoading] = useState(false);
  const [suggestions, setSuggestions] = useState(null);
  const [suggestionsLoading, setSuggestionsLoading] = useState(false);
  const [suggestionsError, setSuggestionsError] = useState(null);
  const [enableSuggestions, setEnableSuggestions] = useState(true);

  const parsePriceOrWarn = () => {
    if (!price.trim()) return 0.0;
    const parsed = Number.parseFloat(price);
    if (!Number.isFinite(parsed) || parsed < 0) {
      enqueueSnackbar('Price must be a valid non-negative number', { variant: 'warning' });
      return null;
    }
    return parsed;
  };

  const runSingleMatch = async () => {
    if (!sku.trim()) {
      enqueueSnackbar('Please enter a SKU name', { variant: 'warning' });
      return;
    }
    const parsedPrice = parsePriceOrWarn();
    if (parsedPrice === null) return;

    setLoading(true);
    setResult(null);
    setSuggestions(null);
    setSuggestionsError(null);
    try {
      const payload = {
        sku_name: sku.trim(),
        domain,
        task,
        price: parsedPrice,
        description,
        category,
      };
      const res = await runInteractiveSingle(payload);
      setResult(res);
      setResultTask(task);
      const firstResult = res.results?.[0] || {};
      enqueueSnackbar('Execution completed successfully', { variant: 'success' });

      if (enableSuggestions) {
        setSuggestionsLoading(true);
        getTemplateSuggestions({
          sku_name: sku.trim(),
          domain,
          exclude_basic_type: firstResult.suggested_basic_type || '',
          exclude_generic_keywords: firstResult.suggested_generic_keywords || '',
        })
          .then((suggRes) => setSuggestions(suggRes))
          .catch((err) => setSuggestionsError(err?.response?.data?.detail || err?.message || 'Unavailable'))
          .finally(() => setSuggestionsLoading(false));
      }
    } catch (err) {
      enqueueSnackbar(`Execution failed: ${err.response?.data?.detail || err.message}`, { variant: 'error' });
    } finally {
      setLoading(false);
    }
  };

  const runAudit = async () => {
    if (!sku.trim()) {
      enqueueSnackbar('Please enter a SKU name', { variant: 'warning' });
      return;
    }
    const parsedPrice = parsePriceOrWarn();
    if (parsedPrice === null) return;

    setAuditLoading(true);
    try {
      const auditTaskToRun = resultTask || task;
      const payload = {
        sku_name: sku.trim(),
        domain: result?.domain || domain,
        task: auditTaskToRun,
        price: parsedPrice,
        description,
        category,
      };
      const auditRes = await runInteractiveAudit(payload);
      setAuditTrace(auditRes);
      setViewMode('audit');
      enqueueSnackbar('Audit telemetry loaded successfully', { variant: 'success' });
    } catch (err) {
      enqueueSnackbar(`Failed to load audit: ${err.response?.data?.detail || err.message}`, { variant: 'error' });
    } finally {
      setAuditLoading(false);
    }
  };

  return {
    viewMode,
    setViewMode,
    auditTrace,
    auditLoading,
    sku,
    setSku,
    price,
    setPrice,
    description,
    setDescription,
    category,
    setCategory,
    task,
    setTask,
    domain,
    setDomain,
    result,
    resultTask,
    loading,
    suggestions,
    suggestionsLoading,
    suggestionsError,
    enableSuggestions,
    setEnableSuggestions,
    runSingleMatch,
    runAudit,
  };
}

using System;
using System.Collections.Generic;
using System.Threading.Tasks;

public sealed class RetryPolicy
{
    private readonly int _maxAttempts;
    private readonly TimeSpan _baseDelay;
    private readonly Func<Exception, bool> _isTransient;

    public RetryPolicy(int maxAttempts, TimeSpan baseDelay, Func<Exception, bool> isTransient)
    {
        if (maxAttempts < 1)
        {
            throw new ArgumentOutOfRangeException(nameof(maxAttempts));
        }
        _maxAttempts = maxAttempts;
        _baseDelay = baseDelay;
        _isTransient = isTransient ?? throw new ArgumentNullException(nameof(isTransient));
    }

    public TimeSpan GetDelay(int attempt)
    {
        double factor = Math.Pow(2, attempt - 1);
        return TimeSpan.FromMilliseconds(_baseDelay.TotalMilliseconds * factor);
    }

    public async Task<T> ExecuteAsync<T>(Func<Task<T>> operation)
    {
        var errors = new List<Exception>();
        for (int attempt = 1; attempt <= _maxAttempts; attempt++)
        {
            try
            {
                return await operation().ConfigureAwait(false);
            }
            catch (Exception ex) when (_isTransient(ex))
            {
                errors.Add(ex);
                if (attempt == _maxAttempts)
                {
                    break;
                }
                await Task.Delay(GetDelay(attempt)).ConfigureAwait(false);
            }
        }
        throw new AggregateException(errors);
    }
}

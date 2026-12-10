"""Research-only DDPM late-step posterior mean; no pose or geometry repair."""
from contextlib import contextmanager


@contextmanager
def late_posterior_mean(scheduler, threshold=200):
    """Keep the original DDPM posterior mean, skip its late variance addition.

    The original step still runs and consumes exactly the same RNG draws.
    The known-channel inpainting, x0 clipping, timetable and network are unchanged.
    This is a diagnostic sampler variant, never installed in production.
    """
    if scheduler.config.prediction_type != 'epsilon' or scheduler.variance_type != 'fixed_small':
        raise ValueError('Diagnostic requires the frozen epsilon/fixed_small DDPM')
    original_step = scheduler.step
    def step(model_output, timestep, sample, *args, **kwargs):
        result = original_step(model_output, timestep, sample, *args, **kwargs)
        if not 0 < int(timestep) <= threshold:
            return result
        previous = scheduler.previous_timestep(timestep)
        alpha = scheduler.alphas_cumprod[timestep]
        previous_alpha = scheduler.alphas_cumprod[previous] if previous >= 0 else scheduler.one
        beta = 1 - alpha
        current_alpha = alpha / previous_alpha
        clean_coefficient = previous_alpha.sqrt() * (1 - current_alpha) / beta
        noisy_coefficient = current_alpha.sqrt() * (1 - previous_alpha) / beta
        result.prev_sample = clean_coefficient * result.pred_original_sample + noisy_coefficient * sample
        return result
    scheduler.step = step
    try:
        yield
    finally:
        scheduler.step = original_step

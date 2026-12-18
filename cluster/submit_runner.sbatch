#!/bin/bash
# One runner of the Boltz screen. The runner takes predictions (one seed of one synthetase / substrate pair,
# round by round: first one structure of every pair, then a second, ...) from $HOME/aaRS_screen until 23 hours
# have passed or none is left. After 23 hours it takes no new one, finishes the current one and, if some are left,
# submits this same script again and exits. If none is left it exits without submitting. See README.txt.
#
# The requested time (24 h) selects Euler's 24 h partition.
# Adjust the resources to what the screen needs (GPU memory, etc.).
#SBATCH --job-name=aaRS_runner
# Slurm cannot expand $SCRATCH here, and without this it would write slurm-<id>.out into the folder the job
# was submitted from (your home). So its own output goes nowhere, and the script below writes everything to
# $SCRATCH/aaRS_screen/logs/runner_<jobid>.out itself.
#SBATCH --output=/dev/null
#SBATCH --error=/dev/null
#SBATCH --time=24:00:00
#SBATCH --gpus=1
#SBATCH --gres=gpumem:20960m
#SBATCH --cpus-per-task=2
#SBATCH --mem-per-cpu=16G
# Example for a GPU with enough memory on Euler:  #SBATCH --gres=gpumem:24g

set -euo pipefail

module load eth_proxy

HOME_DIR="${AARS_HOME_DIR:-$HOME/aaRS_screen}"
SCRATCH_DIR="${AARS_SCRATCH_DIR:-${SCRATCH:-}/aaRS_screen}"

# All output (stdout and stderr) of this runner goes to the log folder in scratch, never to home. If the
# scratch folder cannot be used, the log goes to the temporary folder of the node instead of getting lost.
LOG_DIR="$SCRATCH_DIR/logs"
if [ -z "${AARS_SCRATCH_DIR:-}" ] && [ -z "${SCRATCH:-}" ] || ! mkdir -p "$LOG_DIR" 2>/dev/null; then
    LOG_DIR="${TMPDIR:-/tmp}"
fi
exec > "$LOG_DIR/runner_${SLURM_JOB_ID:-local}.out" 2>&1
echo "runner log: $LOG_DIR/runner_${SLURM_JOB_ID:-local}.out"
export AARS_RUNNER_LOG="$LOG_DIR/runner_${SLURM_JOB_ID:-local}.out"  # kept with failures, see runner.py --list-failed
if [ -z "${AARS_SCRATCH_DIR:-}" ] && [ -z "${SCRATCH:-}" ]; then
    echo "ERROR: \$SCRATCH is not set" >&2
    exit 1
fi

# the preinstalled conda environment with Boltz (edit environment.sh if it is activated differently)
source "$HOME_DIR/environment.sh"

# stop taking new predictions after 23 h (1380 min) so the current one can finish inside the 24 h; none is
# started after 23 h 45 min (the next runner takes it)
python "$HOME_DIR/runner.py" \
    --home-dir "$HOME_DIR" \
    --scratch-dir "$SCRATCH_DIR" \
    --max-runtime-minutes 1380 \
    --hard-stop-minutes 1425

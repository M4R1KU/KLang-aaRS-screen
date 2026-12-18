# Sourced by submit_runner.sbatch: activates the preinstalled conda environment "boltz".
# This file is yours: create_euler_jobs.py never overwrites it once it exists here.

if ! command -v conda >/dev/null 2>&1; then
    # conda is not on the PATH: try the usual places, or load it here (e.g. "module load ...")
    for base in "$HOME/miniconda3" "$HOME/miniforge3" "$HOME/mambaforge" "$HOME/anaconda3"; do
        if [ -f "$base/etc/profile.d/conda.sh" ]; then
            source "$base/etc/profile.d/conda.sh"
            break
        fi
    done
fi

eval "$(conda shell.bash hook)"
conda activate boltz

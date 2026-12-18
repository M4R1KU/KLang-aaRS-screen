Boltz screen on the Euler cluster
=================================

This folder was made by scripts/create_euler_jobs.py. It is the working folder
$HOME/aaRS_screen on the cluster.

Contents
--------
<job>/            one folder per job (one synthetase / substrate pair): the Boltz input
                  (<job>.yaml) and run.json with the exact conditions, including the 5 random seeds.
                  Each seed is one independent Boltz prediction (one diffusion sample, 250 sampling
                  steps). The runners only READ these folders.
msa/              the cached MSAs the inputs refer to, named <hash>.csv like the files in the project's MSA
                  cache (msa/ in the data folder), so copying that cache folder here works too. The runner never asks
                  the MSA server: a job whose MSA file is not here is skipped before it starts and marked
                  failed (see "Rules" below). The MSAs stay here and are used from here; they are not copied to scratch.
manifest.json     all jobs (sorted by name) with their seeds; the runners take one prediction (one seed)
                  at a time, round by round (see "Order of the work")
runner.py         the runner (standard library only)
submit_runner.sbatch   the Slurm script of one runner (edit the resources if needed)
environment.sh    activates the conda environment "boltz" (edit if it is activated differently)
claims.json, claims.lock, claims.json.bak
                  created by the runners to coordinate who takes which prediction (do not edit while
                  runners are active)

Start
-----
1. Copy this folder to the cluster:        rsync -a <this folder>/ euler:aaRS_screen/
2. Start as many runners as you like (they share the work through claims.json):

       sbatch $HOME/aaRS_screen/submit_runner.sbatch

   Do not add --output: the script writes its log to $SCRATCH/aaRS_screen/logs/ by itself, and Slurm's own
   output file (which would end up in the folder you submit from) is switched off.

   A runner takes prediction after prediction for up to 23 hours. After that it takes no new one, finishes the
   one it is working on and, if predictions are left, submits a new runner itself and exits. A runner that finds
   none available exits without submitting a new one.

Order of the work
-----------------
A job (synthetase / substrate pair) has 5 predictions, one per seed. A runner takes ONE prediction at a time:
round 1 is the first seed of every job, round 2 the second seed of every job, and so on up to round 5. Every pair
therefore has one structure as early as possible, and after the second round two, etc. Several runners
can work on the same job at the same time (on different seeds). --status shows how far each round is.

Output
------
$SCRATCH/aaRS_screen/<job>/   seed-<seed>/ for every prediction (Boltz output: boltz_results_*/predictions/
                              *_model_0.cif and confidence files; boltz.log), and result.json (what exactly
                              ran for each seed, when, where)
$SCRATCH/aaRS_screen/logs/    the log of every runner: runner_<Slurm job id>.out (stdout and stderr);
                              nothing is written to your home directory

Look at progress
----------------
    source $HOME/aaRS_screen/environment.sh
    python $HOME/aaRS_screen/runner.py --status

Rules the runners follow
------------------------
- A prediction (one seed of one job) is taken by one runner only: it is claimed under a lock before Boltz starts.
- A prediction whose output already exists is skipped (and counted as done), so nothing is run twice,
  also not after a switch from the older job-by-job runner. The exception: output that the runner itself
  recorded as failed or interrupted in result.json (Boltz can write the structure and then exit with an error)
  does not count; that seed is run again, with --override, and recorded as finished only if Boltz exits with 0. No prediction is started after 23 h 45 min; it
  stays available for the next runner (this is not a failed attempt).
- A job whose MSA file (msa/<hash>.csv) is not in $HOME/aaRS_screen/msa is skipped before one of its
  predictions is claimed and marked failed at once, for all its seeds (no retries; one entry under its job name;
  the reason is in claims.json and shown by --status). After copying the missing files, run
  python runner.py --reset-failed   to make those jobs available again.
- A runner that stops (scancel, time limit) releases its claim. A runner that dies leaves its
  claim; after 3 hours without a heartbeat the prediction is available again and counts as one failed
  attempt. After 3 failed attempts a prediction is given up (see "failed" in --status; the reason is in
  claims.json under "attempts", keyed "<job>#<seed>"). The other seeds of the job go on.
- Stopping runners with scancel does not start new ones. Start a runner again to continue.

Every failure carries the Slurm information of the runner that hit it (Slurm job id, node, partition, GPUs, the runner's
log file): in claims.json under "attempts", and in the job's result.json in scratch: "claims" holds failed attempts that
will be tried again, "failures" the seeds that were given up after the last attempt (all their attempts are listed) and
jobs that were skipped before they started (e.g. for a missing MSA). A seed that succeeds later is removed from both;
once every seed of a job has a prediction or is given up, "claims" is empty. For a runner that died, it is the dead runner's Slurm job. To see it:

    python runner.py --list-failed

To redo failed predictions: python runner.py --reset-failed. That only makes them available again: what they left in
scratch (the seed-<seed> folder, the run record and failure entry in result.json) stays until they run again (Boltz then
overwrites the output). To start them from nothing:

    python runner.py --reset-failed --clean

deletes the seed-<seed> folder of every failed prediction (Boltz output and boltz.log; it says what it removed, also when the
failed run left a structure) and their entries in result.json, then makes them available again. A job that was skipped before
it started (missing MSA) has no folder: only its entry in result.json goes. Predictions that did not fail are never touched.
(By hand: remove their entries from "attempts" in claims.json with no runner active, and delete the seed-<seed> folder.)

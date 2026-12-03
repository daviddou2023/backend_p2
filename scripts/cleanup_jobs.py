from app.core.database import SessionLocal
from app.models.job import Job, JobStatus
from sqlalchemy import select

def cleanup_failed_jobs():
    db = SessionLocal()
    try:
        print("Cleaning up failed jobs...")
        # Find failed jobs
        failed_jobs = db.scalars(
            select(Job).where(Job.status == JobStatus.FAILED.value)
        ).all()
        count = len(failed_jobs)
        
        if count == 0:
            print("No failed jobs found.")
            return

        print(f"Found {count} failed jobs. Deleting...")
        
        # We need to delete logs first if cascade isn't set up (though it is in models)
        # But let's be safe and let SQLAlchemy handle cascade if configured
        # Or just delete the jobs
        
        # Get IDs to show
        ids = [job.id for job in failed_jobs]
        print(f"IDs to delete: {ids}")
        
        # Delete
        for job in failed_jobs:
            db.delete(job)
        db.commit()
        print("Cleanup complete.")
        
    except Exception as e:
        print(f"Error: {e}")
        db.rollback()
    finally:
        db.close()

if __name__ == "__main__":
    cleanup_failed_jobs()

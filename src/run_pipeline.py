"""Run all three stages in order: python src/run_pipeline.py"""
import clean
import generate
import load

if __name__ == "__main__":
    generate.main()
    clean.main()
    load.main()

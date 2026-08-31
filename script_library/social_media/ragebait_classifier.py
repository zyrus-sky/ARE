"""
ARE Script Library — Social Media / Ragebait Classifier
Classifies posts as Hostile/Polarizing/Nuanced based on ragebait score and sentiment.
Adds a ragebait_category column and a compound_outrage_index.
"""
import pandas as pd

# @param ragebait_col {type: "text"}
ragebait_col = "ragebait_score"
# @param high_threshold {type: "slider", min: 70, max: 95, step: 5}
high_threshold = 80
# @param medium_threshold {type: "slider", min: 40, max: 70, step: 5}
medium_threshold = 55


def ragebait_classifier(df: pd.DataFrame) -> pd.DataFrame:
    """Classify posts into Hostile/Polarizing/Nuanced ragebait categories."""
    if ragebait_col not in df.columns:
        print(f"[Ragebait] Column '{ragebait_col}' not found. Available: {list(df.columns)}")
        return df

    def classify(score: float) -> str:
        if score >= high_threshold:   return "Hostile"
        if score >= medium_threshold: return "Polarizing"
        return "Nuanced"

    df["ragebait_category"]    = df[ragebait_col].apply(classify)
    df["compound_outrage_index"] = df[ragebait_col] * 1.15  # amplification factor

    dist = df["ragebait_category"].value_counts().to_dict()
    print(f"[Ragebait Classifier] Categories: {dist}")
    return df


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1:
        df = pd.read_csv(sys.argv[1])
        print(ragebait_classifier(df)[["ragebait_category", "compound_outrage_index"]].head())

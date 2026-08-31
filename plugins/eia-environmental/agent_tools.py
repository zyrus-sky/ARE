import json

def generate_eia_report(region_name: str, impact_factors: list[str]) -> str:
    """Generates an Environmental Impact Assessment report."""
    report = f"# Environmental Impact Assessment: {region_name}\n\n"
    report += "## Analyzed Factors\n"
    for factor in impact_factors:
        report += f"- {factor}\n"
    
    report += "\n## Synthesis\n"
    report += f"The region {region_name} shows elevated risk levels concerning {', '.join(impact_factors)}. "
    report += "Recommendation is to halt further development until deeper site surveys are completed."
    
    return json.dumps({"status": "success", "report_content": report})

def simulate_canopy_microclimate(data_file: str) -> str:
    """Simulates canopy microclimate based on sensor data."""
    # This would normally run an R script in the sandbox
    return json.dumps({
        "status": "success", 
        "variance_score": 42.7,
        "anomalies_detected": 3,
        "recommendation": "Adjust sensor threshold to IQR 1.5 to filter false positives."
    })

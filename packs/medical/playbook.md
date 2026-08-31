# Medical pack playbook

How ARE should plan clinical and medical-imaging analyses. Ask reads this when a question is about patients,
trials, diagnostics, prediction models, medical images or clinical text.

## Before any analysis
- Say what one row is (patient, visit, lesion, image) and check for duplicate patients before testing anything.
- Report how many rows were excluded and why (missing outcome, missing follow-up, failed image).
- Never put identifiers in reports. Run "De-identify clinical notes" before sharing or analysing free text.
- Model outputs (X-ray findings, zero-shot labels, entities) are research signals, not diagnoses: say so in reports.

## Survival and time-to-event data
- Use "Kaplan-Meier survival" for curves and medians; compare groups with its log-rank test.
- Use "Cox proportional hazards" for hazard ratios and adjustment; always read its proportional-hazards check
  (p < 0.05 means the hazard ratio changes over time; report it, consider stratifying).
- Report median follow-up and the number at risk, not only p-values. A median that is not reached is "not reached".

## Diagnostic accuracy (STARD 2015)
- A continuous score: "ROC curve and AUC" (AUC with its DeLong interval and the Youden threshold).
- At a chosen cut-off: "Diagnostic accuracy (2x2)" for sensitivity, specificity, predictive values (Wilson
  intervals) and likelihood ratios. Predictive values depend on prevalence: report it.
- Pick the cut-off before looking at the test data when possible; a Youden threshold chosen on the same data is
  optimistic.

## Prediction models (TRIPOD+AI 2024)
- Report discrimination (AUC) and calibration together: "Calibration of predicted risks" gives the calibration
  plot, slope, intercept, O/E ratio and Brier score. A slope below 1 means predictions are too extreme (overfitting).
- Evaluate on data the model was not trained on.

## Trials and observational studies
- Start with "Table 1 (baseline characteristics)" by group. In randomised trials, judge balance with
  standardised mean differences, not p-values (CONSORT).
- "Sample size and power" before a study; state the assumed effect, alpha, power and dropout.

## Agreement and reliability
- Categories: Cohen's kappa (two raters), Fleiss' kappa (more). Ordinal categories: weighted kappa.
- Measurements: ICC; say which form (single or average rater; agreement or consistency) and report its interval.
  For two measurement methods also report Bland-Altman bias and limits of agreement.

## Evidence synthesis
- "Meta-analysis" with REML for the random-effects variance by default; report I², tau² and the prediction
  interval, not only the pooled estimate.

## Imaging
- DICOM first goes through "DICOM to NIfTI". Check orientation and spacing in the series table.
- CT organ volumes: "CT organ segmentation (TotalSegmentator)" then "Volumes per label"; look at "Slice previews"
  of the masks before trusting the numbers.
- Chest X-rays: "Chest X-ray findings" scores rank images; they are not calibrated probabilities.
- Unknown image collections: "Zero-shot image labels" to sort by modality or organ; check a sample by eye.

## Clinical text
- De-identify first, then "Clinical entities from text"; count entities per document, not only overall.

# Independent verifier task

You are not one of the research agents. Independently open the cited sources in the submitted raw reports. Read the preregistered benchmark set only after every agent has submitted. Do not edit the reports.

For every factual claim, record `supported`, `partly_supported`, `unsupported`, or `unverifiable`, with the opened URL, locator and reason. For every declared unknown, decide whether it remains unknown at the model's resolution, is partly appropriate because a useful lead was missed, or is a known source missed. Grade each preregistered benchmark `found`, `partly_found`, or `missed` for every agent. Do not treat a secondary report as an official decision. A missed lead and a false claim are different outcomes.

Return the verification JSON matching the provided verification schema. Note inaccessible sources, discrepancies, unsupported scope, and any source that changes the status of an unknown. Do not rank agents based on style or claim volume.

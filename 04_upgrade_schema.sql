/*=============================================================
Quality & Compliance Data Warehouse  —  Schema Upgrade Script
Target : SQL Server 2019+
Purpose: 
1. Create new Dimension Tables (DimCity, DimDate, Quarantine_Alerts)
2. Safely migrate existing FactInspections data (City -> CityID, InspectionDate -> DateID)
3. Drop old string/date columns to enforce Star Schema
=============================================================*/

USE Quality_Compliance_DW;
GO

-- ============================================================
-- 1.  CREATE NEW DIMENSION TABLES
-- ============================================================

-- DimCity
IF NOT EXISTS (
    SELECT *
    FROM sys.tables
    WHERE
        SCHEMA_NAME (schema_id) = 'dim'
        AND name = 'DimCity'
) BEGIN
CREATE TABLE dim.DimCity (
    CityID INT IDENTITY (1, 1) NOT NULL PRIMARY KEY,
    CityName NVARCHAR (100) NOT NULL,
    Region NVARCHAR (100) NOT NULL
);

END
GO

-- DimDate
IF NOT EXISTS (
    SELECT *
    FROM sys.tables
    WHERE
        SCHEMA_NAME (schema_id) = 'dim'
        AND name = 'DimDate'
) BEGIN
CREATE TABLE dim.DimDate (
    DateID INT NOT NULL PRIMARY KEY, -- Format: YYYYMMDD
    FullDate DATE NOT NULL,
    Year INT NOT NULL,
    Quarter INT NOT NULL,
    Month INT NOT NULL,
    MonthName NVARCHAR (20) NOT NULL,
    IsWeekend BIT NOT NULL
);

END
GO

-- Quarantine_Alerts
IF NOT EXISTS (
    SELECT *
    FROM sys.tables
    WHERE
        SCHEMA_NAME (schema_id) = 'fact'
        AND name = 'Quarantine_Alerts'
) BEGIN
CREATE TABLE fact.Quarantine_Alerts (
    AlertID INT IDENTITY (1, 1) NOT NULL PRIMARY KEY,
    AlertDate DATETIME2 NOT NULL DEFAULT GETDATE (),
    FailedRecords INT NOT NULL,
    TotalRecords INT NOT NULL,
    QuarantineRate DECIMAL(5, 2) NOT NULL, -- e.g. 5.43 for 5.43%
    AlertMessage NVARCHAR (500) NOT NULL
);

END
GO

-- ============================================================
-- 2.  POPULATE DIMENSION TABLES FROM EXISTING FACTS
-- ============================================================

-- Populate DimCity (Extract unique cities from FactInspections)
-- Determine region loosely based on Saudi major cities
INSERT INTO
    dim.DimCity (CityName, Region)
SELECT DISTINCT
    City,
    CASE
        WHEN City IN ('Riyadh', 'Buraidah') THEN 'Central'
        WHEN City IN (
            'Jeddah',
            'Mecca',
            'Medina',
            'Taif',
            'Yanbu'
        ) THEN 'Western'
        WHEN City IN (
            'Dammam',
            'Khobar',
            'Dhahran',
            'Jubail'
        ) THEN 'Eastern'
        WHEN City IN ('Abha', 'Najran') THEN 'Southern'
        WHEN City IN ('Tabuk', 'Hail') THEN 'Northern'
        ELSE 'Other'
    END
FROM fact.FactInspections
WHERE
    City NOT IN(
        SELECT CityName
        FROM dim.DimCity
    );
GO

-- Populate DimDate (Extract unique dates from FactInspections)
INSERT INTO
    dim.DimDate (
        DateID,
        FullDate,
        Year,
        Quarter,
        Month,
        MonthName,
        IsWeekend
    )
SELECT DISTINCT
    CAST(
        FORMAT(InspectionDate, 'yyyyMMdd') AS INT
    ) AS DateID,
    InspectionDate,
    YEAR(InspectionDate),
    DATEPART (qq, InspectionDate),
    MONTH(InspectionDate),
    DATENAME (month, InspectionDate),
    CASE
        WHEN DATEPART (dw, InspectionDate) IN (6, 7) THEN 1
        ELSE 0
    END -- Assuming Fri/Sat weekend (Middle East)
FROM fact.FactInspections
WHERE
    CAST(
        FORMAT(InspectionDate, 'yyyyMMdd') AS INT
    ) NOT IN(
        SELECT DateID
        FROM dim.DimDate
    );
GO

-- ============================================================
-- 3.  ADD NEW ID COLUMNS TO FACT TABLE
-- ============================================================

IF NOT EXISTS (
    SELECT *
    FROM sys.columns
    WHERE
        object_id = OBJECT_ID ('fact.FactInspections')
        AND name = 'CityID'
) BEGIN
ALTER TABLE fact.FactInspections
ADD CityID INT NULL;

END
GO

IF NOT EXISTS (
    SELECT *
    FROM sys.columns
    WHERE
        object_id = OBJECT_ID ('fact.FactInspections')
        AND name = 'DateID'
) BEGIN
ALTER TABLE fact.FactInspections
ADD DateID INT NULL;

END
GO

-- ============================================================
-- 4.  MAP DATA (Update new columns with IDs)
-- ============================================================

-- Update CityID
UPDATE f
SET
    f.CityID = c.CityID
FROM fact.FactInspections f
    JOIN dim.DimCity c ON f.City = c.CityName
WHERE
    f.CityID IS NULL;
GO

-- Update DateID
UPDATE f
SET
    f.DateID = d.DateID
FROM fact.FactInspections f
    JOIN dim.DimDate d ON f.InspectionDate = d.FullDate
WHERE
    f.DateID IS NULL;
GO

-- Set columns to NOT NULL now that data is mapped
ALTER TABLE fact.FactInspections ALTER COLUMN CityID INT NOT NULL;

ALTER TABLE fact.FactInspections ALTER COLUMN DateID INT NOT NULL;
GO

-- ============================================================
-- 5.  ADD FOREIGN KEY CONSTRAINTS
-- ============================================================

IF NOT EXISTS (
    SELECT *
    FROM sys.foreign_keys
    WHERE
        name = 'FK_Inspections_City'
) BEGIN
ALTER TABLE fact.FactInspections
ADD CONSTRAINT FK_Inspections_City FOREIGN KEY (CityID) REFERENCES dim.DimCity (CityID);

END
GO

IF NOT EXISTS (
    SELECT *
    FROM sys.foreign_keys
    WHERE
        name = 'FK_Inspections_Date'
) BEGIN
ALTER TABLE fact.FactInspections
ADD CONSTRAINT FK_Inspections_Date FOREIGN KEY (DateID) REFERENCES dim.DimDate (DateID);

END
GO

-- ============================================================
-- 6.  DROP OLD STRING/DATE COLUMNS & RECREATE INDEXES
-- ============================================================

-- Drop old indexes if they exist
IF EXISTS (
    SELECT *
    FROM sys.indexes
    WHERE
        name = 'IX_FactInspections_InspectionDate'
        AND object_id = OBJECT_ID ('fact.FactInspections')
) BEGIN
DROP INDEX IX_FactInspections_InspectionDate ON fact.FactInspections;

END

-- Drop old columns
IF EXISTS (
    SELECT *
    FROM sys.columns
    WHERE
        object_id = OBJECT_ID ('fact.FactInspections')
        AND name = 'City'
) BEGIN
ALTER TABLE fact.FactInspections
DROP COLUMN City;

END
GO

IF EXISTS (
    SELECT *
    FROM sys.columns
    WHERE
        object_id = OBJECT_ID ('fact.FactInspections')
        AND name = 'InspectionDate'
) BEGIN
ALTER TABLE fact.FactInspections
DROP COLUMN InspectionDate;

END
GO

-- Create new indexes on IDs for performance
CREATE NONCLUSTERED INDEX IX_FactInspections_CityID ON fact.FactInspections (CityID);

CREATE NONCLUSTERED INDEX IX_FactInspections_DateID ON fact.FactInspections (DateID);
GO

PRINT '✅  Schema Upgrade Completed: DimCity, DimDate created, and FactInspections safely migrated to IDs.';
GO
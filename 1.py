import arcpy

# Set working geodatabase
arcpy.env.workspace = r"C:\GIS\Projects\FireServiceAnalysis\Fire_Service.gdb"
arcpy.env.overwriteOutput = True
# SETUP: Define inputs and workspace

network_dataset = r"C:\Users\Projects\Fire_Service\Fire_Service.gdb\NetworkData\ABC"
Fire_stations = r"C:\GIS\Projects\FireServiceAnalysis\Fire_Service.shp"
Hospitals = r"C:\GIS\Projects\FireServiceAnalysis\Outputs\Hospitals.shp"
Schools = r"C:\GIS\Projects\FireServiceAnalysis\Outputs\Schools.shp"
# STEP 1: Project fire stations to network CRS

Fire_stations_projected1 = "Fire_Stations"
arcpy.Project_management(Fire_stations, Fire_stations_projected1, arcpy.Describe(network_dataset).spatialReference)
print("Existing Fire station projected to the network dataset")
# STEP 2: Convert hospital and school polygons to centroid points

hospitals_points = "Hospitals"
schools_points = "Schools"
arcpy.FeatureToPoint_management(Hospitals, hospitals_points, "INSIDE")
arcpy.FeatureToPoint_management(Schools, schools_points, "INSIDE")
print("Schools and Hospitals converted to points")
# STEP 3: Project hospital/school points to network CRS

hospitals_points_proj = "Hospitals_Points"
schools_points_proj = "Schools_Points"
arcpy.Project_management(hospitals_points, hospitals_points_proj, arcpy.Describe(network_dataset).spatialReference)
arcpy.Project_management(schools_points, schools_points_proj, arcpy.Describe(network_dataset).spatialReference)
print("Converted points projected to the network dataset")
# STEP 4: Create service area from fire stations

def create_service_area(input_facilities, output_prefix):
    sa_layer = output_prefix + "_Layer"
    
    result = arcpy.na.MakeServiceAreaLayer(
        in_network_dataset=network_dataset,
        out_network_analysis_layer=sa_layer,
        impedance_attribute="Length",                  #Impedance as Length
        travel_from_to="TRAVEL_FROM",
        default_break_values="1000 2000 3000 4000",   # Create the sevice area from 1- 4 km
        polygon_type="DETAILED_POLYS",
        merge="NO_MERGE",
        nesting_type="RINGS",
        line_type="TRUE_LINES"                        # Enable road network output
    )
    
    sa_layer_object = result.getOutput(0)
    sublayer_names = arcpy.na.GetNAClassNames(sa_layer_object)
    facilities_layer = sublayer_names["Facilities"]
    
    arcpy.na.AddLocations(sa_layer_object, facilities_layer, input_facilities, "", "")
    arcpy.na.Solve(sa_layer_object)
    
    # Export service area polygons
    output_fc = f"{output_prefix}_ServiceArea"
    arcpy.CopyFeatures_management(sublayer_names["SAPolygons"], output_fc)

    # Export roads/net lines used
    roads_output = f"Roads_Net_{output_prefix}"
    arcpy.CopyFeatures_management(sublayer_names["SALines"], roads_output)
    
    return output_fc, roads_output
    
# STEP 5: Find underserved points not intersecting service areas

def find_underserved_points(facility_points, service_area_polygons, output_name):
    # Prepare and clean up temporary layers
    sa_layer = "ServiceAreaLayer"
    if arcpy.Exists(sa_layer):
        arcpy.Delete_management(sa_layer)
    
    # Create layers for service area and facility points
    arcpy.MakeFeatureLayer_management(service_area_polygons, sa_layer)
    arcpy.MakeFeatureLayer_management(facility_points, "TempLayer")
    
    # Select points that are outside (not intersecting) the service area
    arcpy.SelectLayerByLocation_management("TempLayer", "INTERSECT", sa_layer, selection_type="NEW_SELECTION")
    arcpy.SelectLayerByAttribute_management("TempLayer", "SWITCH_SELECTION")
    
    # Export underserved points to a new feature class
    arcpy.CopyFeatures_management("TempLayer", output_name)
    
    # Clean up temporary layers
    arcpy.Delete_management(sa_layer)
    arcpy.Delete_management("TempLayer")
    
    return output_name
    
# STEP 6: Create service areas and underserved facility layers

# Create feature layers for fire stations and facilities
arcpy.MakeFeatureLayer_management(Fire_stations_projected1, "FireStations_Layer")
arcpy.MakeFeatureLayer_management(hospitals_points_proj, "Hospitals_Layer")
arcpy.MakeFeatureLayer_management(schools_points_proj, "Schools_Layer")

# Define facility types and corresponding layers
facility_data = [
    {"name": "Hospitals", "points": "Hospitals_Layer"},
    {"name": "Schools", "points": "Schools_Layer"},
]

# Initialize lists to store outputs
underserved_outputs = []
roads_network_outputs = []

# Loop through facilities to generate service areas and identify underserved locations
for item in facility_data:
    sa_result, roads_result = create_service_area("FireStations_Layer", f"SA_{item['name']}")
    underserved_result = find_underserved_points(item["points"], sa_result, f"Underserved_{item['name']}")
    
    underserved_outputs.append(underserved_result)
    roads_network_outputs.append(roads_result)
    
# STEP 7: Combine underserved points and calculate service gaps

# Merge all underserved facility points into one layer
combined_underserved = "Underserved_Combined_"
arcpy.Merge_management(underserved_outputs, combined_underserved)

# Create a convex hull boundary around underserved points
convex_hull = "Underserved_ConvexHull_"
arcpy.MinimumBoundingGeometry_management(combined_underserved, convex_hull, "CONVEX_HULL", "ALL")

# Merge individual service area layers into a combined service area layer
service_areas = [f"SA_{item['name']}_ServiceArea" for item in facility_data]
combined_service_area = "ServiceArea_Combined_"
arcpy.Merge_management(service_areas, combined_service_area)

# Identify the actual gap polygon by erasing served area from convex hull
gap_polygon = "Underserved_Gap_"
arcpy.Erase_analysis(convex_hull, combined_service_area, gap_polygon)

print("Undeseved gap Identified")
# STEP 8: Identify farthest underserved point

# Generate a near table between underserved points and fire stations
arcpy.GenerateNearTable_analysis(
    combined_underserved, Fire_stations_projected1, "NearTable",
    search_radius="", location="NO_LOCATION", angle="NO_ANGLE", closest="ALL"
)

# Loop to find the underserved point with the maximum distance from any fire station
farthest_oid, max_dist = None, -1
with arcpy.da.SearchCursor("NearTable", ["IN_FID", "NEAR_DIST"]) as cursor:
    for row in cursor:
        if row[1] > max_dist:
            max_dist = row[1]
            farthest_oid = row[0]

# Select the farthest underserved point and save it as a new feature class
arcpy.MakeFeatureLayer_management(combined_underserved, "Combined_Underserved_Lyr")
oid_field = arcpy.Describe(combined_underserved).OIDFieldName
arcpy.SelectLayerByAttribute_management("Combined_Underserved_Lyr", "NEW_SELECTION", f"{oid_field} = {farthest_oid}")
arcpy.CopyFeatures_management("Combined_Underserved_Lyr", "Farthest_Point")

# STEP 9: Create buffer and identify Safe Zone

arcpy.Buffer_analysis("Farthest_Point", "Farthest_Buffer", "100 Meters")
arcpy.Erase_analysis(gap_polygon, "Farthest_Buffer", "Safe_Zone")

# STEP 10: Propose new fire station location

# Check if Safe Zone exists and use it to place the new station near the farthest underserved point
final_new_station = "New_Fire_Station"

if int(arcpy.GetCount_management("Safe_Zone")[0]) > 0:
    # Convert Safe Zone polygon to interior points
    safe_zone_boundary_pts = "Safe_Zone_BoundaryPts"
    arcpy.FeatureToPoint_management("Safe_Zone", safe_zone_boundary_pts, "INSIDE")
    
    # Find the point in the Safe Zone closest to the farthest underserved point
    arcpy.GenerateNearTable_analysis(
        safe_zone_boundary_pts, "Farthest_Point", "SafeZone_Near", search_radius="", location="LOCATION"
    )
    
    # Get the ID of the closest Safe Zone point
    closest_fid = None
    with arcpy.da.SearchCursor("SafeZone_Near", ["IN_FID"]) as cursor:
        for row in cursor:
            closest_fid = row[0]
            break

    # Select and export the closest Safe Zone point as the proposed new station location
    arcpy.MakeFeatureLayer_management(safe_zone_boundary_pts, "SafeZonePts_Lyr")
    arcpy.SelectLayerByAttribute_management("SafeZonePts_Lyr", "NEW_SELECTION", f"OBJECTID = {closest_fid}")
    arcpy.CopyFeatures_management("SafeZonePts_Lyr", final_new_station)

    print("Proposed station placed at the nearest Safe Zone point to the farthest underserved facility.")
else:
    # If no Safe Zone is found, place the station directly at the farthest underserved point
    arcpy.CopyFeatures_management("Farthest_Point", final_new_station)
    print("No safe zone found. Proposed station placed at farthest underserved facility.")

# Combine road Networks
combined_roads_network = "Roads_Net_Combined"
arcpy.Merge_management(roads_network_outputs, combined_roads_network)

print("Done. Proposed fire station saved as:", final_new_station)

# Summarizing the result

def summarize_service_coverage(service_area_fc, underserved_fc, original_fc, facility_type):

    # Create bins for each band
    distance_bins = {
        "0 - 1Km": 0,
        "1 - 2Km": 0,
        "2 - 3Km": 0,
        "3 - 4Km": 0
    }

    # Project original facilities (centroids) to network CRS if needed
    facility_points = f"{facility_type}_Points_For_Summary"
    arcpy.FeatureToPoint_management(original_fc, facility_points, "INSIDE")
    facility_points_proj = f"{facility_type}_Points_Project"
    arcpy.Project_management(facility_points, facility_points_proj, arcpy.Describe(service_area_fc).spatialReference)

    # Run Near tool to measure distance from each facility to the closest fire station
    near_table = f"NearTable_{facility_type}"
    arcpy.GenerateNearTable_analysis(
        facility_points_proj, Fire_stations_projected1, near_table,
        search_radius="4000", location="NO_LOCATION", angle="NO_ANGLE", closest="1"
    )

    # Count distances in bins
    with arcpy.da.SearchCursor(near_table, ["NEAR_DIST"]) as cursor:
        for row in cursor:
            dist = row[0]
            if dist <= 1000:
                distance_bins["0 - 1Km"] += 1
            elif dist <= 2000:
                distance_bins["1 - 2Km"] += 1
            elif dist <= 3000:
                distance_bins["2 - 3Km"] += 1
            elif dist <= 4000:
                distance_bins["3 - 4Km"] += 1

    # Count underserved and total
    underserved_count = int(arcpy.GetCount_management(underserved_fc)[0])
    total_count = int(arcpy.GetCount_management(original_fc)[0])
    served_count = total_count - underserved_count

    served_pct = round((served_count / total_count) * 100, 2)
    unserved_pct = round((underserved_count / total_count) * 100, 2)

    return [
        facility_type,
        distance_bins["0 - 1Km"],
        distance_bins["1 - 2Km"],
        distance_bins["2 - 3Km"],
        distance_bins["3 - 4Km"],
        underserved_count,
        total_count,
        f"{served_pct:.2f}%",
        f"{unserved_pct:.2f}%"
    ]
import csv

# Table generation
table_header = ["Facility Type", "0 - 1Km", "1 - 2Km", "2 - 3Km", "3 - 4Km", "Underserved", "Total", "Served", "Unserved"]
schools_row = summarize_service_coverage("SA_Schools_ServiceArea", "Underserved_Schools", Schools, "Schools")
hospitals_row = summarize_service_coverage("SA_Hospitals_ServiceArea", "Underserved_Hospitals", Hospitals, "Hospitals")

# Save summary table to CSV
output_csv = r"C:\GIS\Projects\FireServiceAnalysis\Facility_Service_Coverage1.csv"

with open(output_csv, "w", newline="") as csvfile:
    writer = csv.writer(csvfile)
    writer.writerow(table_header)
    writer.writerow(schools_row)
    writer.writerow(hospitals_row)

print("Facility service coverage summary exported to CSV:", output_csv)

